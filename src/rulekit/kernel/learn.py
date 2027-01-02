"""Learn: read facts off the saturated obligation graph of one sentence.

This is the general fold's extraction side — no patterns, no vocabulary:
purely the bindings. A declarative sentence whose verb found its subject
(and object, and whose values found what they quantify) yields facts; what
didn't bind yields nothing (definitive-or-decline, localized).
"""

from __future__ import annotations
from dataclasses import dataclass, replace

from .reference_identity import reference_from_unit
from .elapsed_time import subject_event_attribution

from ..data.registry import Registry
from .event_evidence import conjunct_id, event_id
from .model import (
    AnchorQuantity,
    BatchEvidence,
    EventTime,
    Existential,
    Fact,
    LocationEvent,
    Membership,
    Predication,
    Price,
    Provenance,
    QualifiedQuantity,
    Quantity,
    Rate,
    Reading,
    Unit,
    VerbalRelation,
)
from .temporal import normalize_perspective
from .temporal_scope import account_time, trailing_time
from .obligations import _crosses_clause_boundary


def _bound(unit: Unit, need: str) -> Unit | None:
    for ob in unit.obligations():
        if ob.need == need and ob.met and isinstance(ob.target, Unit):
            return ob.target
    return None


def _restriction_object(reading: Reading, subject: Unit, verb: Unit, reg: Registry) -> bool:
    """A PP restricting a universal subject cannot supply its own holder.

    The nearest noun heuristic can bind the matrix predicate to the last
    object in a chain of restrictions. Follow actual attachments, even if
    the complete restriction falls outside the quantified reader.
    """
    restricted: set[int] = set()
    for unit in reading.units:
        if unit is verb:
            break
        if unit.sense() == "quantifier" and reg.unit_in_category(unit, "universal_plural_quantifier"):
            collection = _bound(unit, "collection")
            if collection is not None:
                restricted.add(collection.uid)
        elif restricted and unit.sense() == "preposition":
            anchor = _bound(unit, "anchor")
            obj = _bound(unit, "object")
            if anchor is not None and anchor.uid in restricted and obj is not None:
                if obj is subject or anchor is subject:
                    return True
                restricted.add(obj.uid)
    return False


def _is_nonactual_infinitival_governor(unit: Unit, reg: Registry) -> bool:
    """Whether ``unit`` governs a non-actual ``to``-infinitive complement."""
    fold = unit.features.get("fold", "")
    lemma = _lemma(unit)
    if reg.word_in_category(fold, "prospective_infinitival_governor"):
        return True
    if reg.word_in_category(fold, "former_habit_auxiliary"):
        return True
    if reg.word_in_category(lemma, "goal_predicate"):
        return True
    # Avoid matching the surface-only prospective child by lemma ("went").
    return (
        reg.word_in_category(fold, "nonactual_infinitival_governor")
        or (
            reg.word_in_category(lemma, "nonactual_infinitival_governor")
            and not reg.word_in_category(lemma, "motion")
        )
    )


@dataclass(frozen=True)
class ClauseQualification:
    """Structured qualification metadata for a non-actual, conditional,
    counterfactual, epistemic, or speaker-attributed clause."""

    scope: str  # "conditional" | "counterfactual" | "nonactual" | "epistemic" | "attributed"
    marker: str
    speaker: str | None = None


def _speaker_for_verb(unit: Unit) -> str | None:
    subj = _bound(unit, "subject")
    if subj is None:
        return None
    if subj.sense() == "pronoun" and _bound(subj, "refers") is None:
        return None
    return _lemma(subj)


def _emit_qualified_quantity(
    facts: list[Fact],
    reading: Reading,
    prov: Provenance,
    subject: Unit | None,
    verb: Unit,
    dobj: Unit | None,
    qual: ClauseQualification,
    reg: Registry,
    quantifies: dict[int, Unit],
) -> bool:
    """Preserve a qualified counted proposition as a first-class
    `QualifiedQuantity` fact instead of silently discarding the evidence."""
    if subject is None or dobj is None:
        return False
    if dobj.features.get("value_kind") == "count" and dobj.sense() == "noun":
        value = float(dobj.features["value"])
    elif dobj.uid in quantifies:
        value = float(quantifies[dobj.uid].features["value"])
    else:
        return False
    measure = _lemma(dobj)
    if measure == _MEASURE_ANAPHOR_UNRESOLVED:
        return False
    try:
        pos = reading.units.index(dobj)
    except ValueError:
        pos = 0
    facts.append(
        QualifiedQuantity(
            provenance=prov,
            entity=_lemma(subject),
            entity_ref=reference_from_unit(subject),
            measure=measure,
            measure_qualifier=_qualifier(dobj) or _measure_substance(reading, dobj, reg),
            value=value,
            verb=_lemma(verb),
            scope=qual.scope,
            marker=qual.marker,
            speaker=qual.speaker,
            position=pos,
        )
    )
    return True


def _governs_nonactual_infinitive(
    reading: Reading, verb_idx: int, reg: Registry
) -> ClauseQualification | None:
    """'Tom HAS to read 6 chapters' / 'Tom is GOING to buy 5 apples' /
    'Tom is ABOUT to buy 5 apples' / 'Tom STOPPED buying 5 apples' /
    'Tom is TOO tired to carry 5 boxes' / 'Tom is YET to buy 5 books' —
    when a non-actual, prospective, counterfactual, or interruption governor
    scopes an embedded verb, return its ClauseQualification so the matrix verb
    does not fold the embedded counted object as a realized holding or event."""
    from .patterns import is_finite_verb_form

    units = reading.units
    verb = units[verb_idx]
    verb_lemma = _lemma(verb)
    # Non-actual gerund governors & aspectual interruption ("stopped buying 5 apples",
    # "urges buying 5 books", "skipped buying 5 books", "feared Tom buying 5 books")
    if reg.word_in_category(verb_lemma, "nonactual_gerund_governor"):
        j = verb_idx + 1
        while j < len(units) and units[j].sense() in {"adverb", "negator"}:
            j += 1
        while j < len(units) and units[j].sense() in {"article", "adjective", "noun", "name", "pronoun", "possessive"}:
            j += 1
        while j < len(units) and units[j].sense() in {"adverb", "negator"}:
            j += 1
        if j < len(units) and units[j].sense() == "verb" and not is_finite_verb_form(
            units[j].features.get("fold", ""), _lemma(units[j]), reg
        ):
            return ClauseQualification("nonactual", verb_lemma)
    # Intransitive preventative & prepositional non-actual gerund
    # ("Tom abstained/refrained from eating 3 cookies", "Tom balked at buying
    # 5 books", "Tom reneged on paying 20 dollars", "Mary objected to Tom buying 5 books")
    if reg.word_in_category(verb_lemma, "prepositional_nonactual_gerund_verb"):
        j = verb_idx + 1
        while j < len(units) and units[j].sense() in {"adverb", "negator"}:
            j += 1
        if j + 1 < len(units) and units[j].sense() == "preposition":
            k = j + 1
            while k < len(units) and units[k].sense() in {"adverb", "negator"}:
                k += 1
            while k < len(units) and units[k].sense() in {"article", "adjective", "noun", "name", "pronoun", "possessive"}:
                k += 1
            while k < len(units) and units[k].sense() in {"adverb", "negator"}:
                k += 1
            if k < len(units) and units[k].sense() == "verb" and not is_finite_verb_form(
                units[k].features.get("fold", ""), _lemma(units[k]), reg
            ):
                return ClauseQualification("nonactual", verb_lemma)
    # Transitive & passive preventative ("Mary stopped/kept/prevented Tom from buying 5 apples",
    # "Tom was prohibited/prevented/stopped from buying 5 books")
    if reg.word_in_category(verb_lemma, "preventative_from_verb"):
        p_aux = verb_idx - 1
        while p_aux >= 0 and units[p_aux].sense() in {"adverb", "negator"}:
            p_aux -= 1
        is_passive = p_aux >= 0 and reg.word_in_category(units[p_aux].features.get("fold", ""), "copula")
        j = verb_idx + 1
        saw_obj = False
        while j < len(units) and units[j].sense() in {"article", "adjective", "noun", "name", "pronoun", "adverb"}:
            if units[j].sense() in {"noun", "name", "pronoun"}:
                saw_obj = True
            j += 1
        if (
            (saw_obj or is_passive)
            and j + 1 < len(units)
            and reg.word_in_category(_lemma(units[j]), "from_source_preposition")
        ):
            k = j + 1
            while k < len(units) and units[k].sense() in {"adverb", "negator"}:
                k += 1
            if k < len(units) and units[k].sense() == "verb" and not is_finite_verb_form(
                units[k].features.get("fold", ""), _lemma(units[k]), reg
            ):
                return ClauseQualification("counterfactual", verb_lemma)
    # Deontic semi-modal ("Tom had better buy 5 books")
    if reg.word_in_category(verb.features.get("fold", ""), "plain_have_state"):
        j = verb_idx + 1
        while j < len(units) and units[j].sense() in {"adverb", "negator"}:
            if reg.word_in_category(_lemma(units[j]), "semi_modal_better_adverb"):
                k = j + 1
                while k < len(units) and units[k].sense() in {"adverb", "negator"}:
                    k += 1
                if k < len(units) and units[k].sense() == "verb":
                    return ClauseQualification("nonactual", f"{verb.features.get('fold', verb_lemma)} {_lemma(units[j])}")
            j += 1
    # Copula + excess-degree ("too ADJ to V") / prospective "yet to V" /
    # "ADJ for NP to V" / prospective preposition / non-actual adjective /
    # passive raising or preventative participle + infinitive/gerund
    if reg.word_in_category(verb.features.get("fold", ""), "copula"):
        j = verb_idx + 1
        while j < len(units) and units[j].sense() in {"adverb", "negator"}:
            if reg.word_in_category(_lemma(units[j]), "yet_prospective_adverb"):
                k = j + 1
                while k < len(units) and units[k].sense() in {"adverb", "negator"}:
                    k += 1
                if (
                    k + 1 < len(units)
                    and reg.word_in_category(_lemma(units[k]), "infinitival_marker")
                    and units[k + 1].sense() == "verb"
                ):
                    return ClauseQualification("nonactual", _lemma(units[j]))
            if reg.word_in_category(_lemma(units[j]), "excess_degree_adverb"):
                k = j + 1
                if k < len(units) and units[k].sense() in {"adjective", "adverb"}:
                    m = k + 1
                    while m < len(units) and units[m].sense() in {"adverb", "negator"}:
                        m += 1
                    if (
                        m + 1 < len(units)
                        and reg.word_in_category(_lemma(units[m]), "infinitival_marker")
                        and units[m + 1].sense() == "verb"
                    ):
                        return ClauseQualification("counterfactual", f"{_lemma(units[j])} {_lemma(units[k])}")
            j += 1
        if j < len(units):
            u_j = units[j]
            k = j + 1
            while k < len(units) and units[k].sense() in {"adverb", "negator"}:
                k += 1
            if (
                k < len(units)
                and reg.word_in_category(_lemma(u_j), "prospective_due_preposition")
                and units[k].sense() == "verb"
            ):
                return ClauseQualification("nonactual", _lemma(u_j))
            if (
                k + 1 < len(units)
                and reg.word_in_category(_lemma(u_j), "prospective_preposition")
                and reg.word_in_category(_lemma(units[k]), "infinitival_marker")
                and units[k + 1].sense() == "verb"
            ):
                return ClauseQualification("nonactual", _lemma(u_j))
            if (
                u_j.sense() == "adjective"
                and reg.word_in_category(_lemma(u_j), "nonactual_infinitival_adjective")
                and k + 1 < len(units)
                and reg.word_in_category(_lemma(units[k]), "infinitival_marker")
                and units[k + 1].sense() == "verb"
            ):
                return ClauseQualification("nonactual", _lemma(u_j))
            # "It is ADJ for NP to V"
            if (
                u_j.sense() == "adjective"
                and k < len(units)
                and reg.word_in_category(_lemma(units[k]), "for_infinitive_preposition")
            ):
                m = k + 1
                saw_np = False
                while m < len(units) and units[m].sense() in {"article", "adjective", "noun", "name", "pronoun", "possessive"}:
                    if units[m].sense() in {"noun", "name", "pronoun"}:
                        saw_np = True
                    m += 1
                while m < len(units) and units[m].sense() in {"adverb", "negator"}:
                    m += 1
                if (
                    saw_np
                    and m + 1 < len(units)
                    and reg.word_in_category(_lemma(units[m]), "infinitival_marker")
                    and units[m + 1].sense() == "verb"
                ):
                    return ClauseQualification("nonactual", _lemma(u_j))
            if u_j.sense() == "verb" and (
                _is_nonactual_infinitival_governor(u_j, reg)
                or reg.word_in_category(_lemma(u_j), "object_control_nonactual_verb")
                or reg.word_in_category(_lemma(u_j), "clausal_attitude_verb")
                or reg.word_in_category(_lemma(u_j), "preventative_from_verb")
            ):
                if (
                    k + 1 < len(units)
                    and reg.word_in_category(_lemma(units[k]), "infinitival_marker")
                    and units[k + 1].sense() == "verb"
                ):
                    return ClauseQualification("nonactual", _lemma(u_j))
                if (
                    reg.word_in_category(_lemma(u_j), "preventative_from_verb")
                    and k + 1 < len(units)
                    and reg.word_in_category(_lemma(units[k]), "from_source_preposition")
                    and units[k + 1].sense() == "verb"
                    and not is_finite_verb_form(
                        units[k + 1].features.get("fold", ""), _lemma(units[k + 1]), reg
                    )
                ):
                    return ClauseQualification("counterfactual", _lemma(u_j))
    # Verb + for NP to V ("waited/hoped/arranged for Tom to buy 5 books")
    if (
        reg.word_in_category(verb_lemma, "for_infinitive_governor_verb")
        or _is_nonactual_infinitival_governor(verb, reg)
        or reg.word_in_category(verb_lemma, "object_control_nonactual_verb")
    ):
        j_for = verb_idx + 1
        while j_for < len(units) and units[j_for].sense() in {"adverb", "negator"}:
            j_for += 1
        if j_for < len(units) and reg.word_in_category(_lemma(units[j_for]), "for_infinitive_preposition"):
            m = j_for + 1
            saw_np = False
            while m < len(units) and units[m].sense() in {"article", "adjective", "noun", "name", "pronoun", "possessive"}:
                if units[m].sense() in {"noun", "name", "pronoun"}:
                    saw_np = True
                m += 1
            while m < len(units) and units[m].sense() in {"adverb", "negator"}:
                m += 1
            if (
                saw_np
                and m + 1 < len(units)
                and reg.word_in_category(_lemma(units[m]), "infinitival_marker")
                and units[m + 1].sense() == "verb"
            ):
                return ClauseQualification("nonactual", verb_lemma)
    if not _is_nonactual_infinitival_governor(verb, reg):
        return None
    j = verb_idx + 1
    while j < len(units) and units[j].sense() in {"adverb", "negator"}:
        j += 1
    # Only explicit object-control verbs ("allow/require/permit/request/warn
    # Tom to V") cross an intervening object NP; subject-control "have"/"used"
    # + NP + "to V" ("had $17 to spend", "used 5 potatoes to make fries") are
    # ordinary purpose clauses whose direct object is an actual quantity.
    if (
        reg.word_in_category(verb_lemma, "object_control_nonactual_verb")
        and j < len(units)
        and (
            units[j].sense() in {"article", "adjective", "noun", "name", "pronoun"}
            or (
                units[j].sense() == "preposition"
                and j + 1 < len(units)
                and units[j + 1].sense() in {"article", "adjective", "noun", "name", "pronoun"}
            )
        )
    ):
        obj_start = j + 1 if units[j].sense() == "preposition" else j
        obj_end = obj_start
        while obj_end < len(units) and units[obj_end].sense() in {"article", "adjective", "noun", "name", "pronoun"}:
            obj_end += 1
        # A counted inanimate theme followed by a purpose infinitive
        # ("ordered 5 pizzas to share with friends") is an actual matrix event,
        # not an object-control command ("ordered Tom to buy 5 books").
        if any(
            u.features.get("value") is not None and not reg.word_in_category(_lemma(u), "animate")
            for u in units[obj_start:obj_end]
        ):
            return None
        j = obj_end
        while j < len(units) and units[j].sense() in {"adverb", "negator"}:
            j += 1
    if j >= len(units) or not reg.word_in_category(_lemma(units[j]), "infinitival_marker"):
        return None
    k = j + 1
    while k < len(units) and units[k].sense() in {"adverb", "negator"}:
        k += 1
    if k < len(units) and units[k].sense() == "verb":
        return ClauseQualification("nonactual", verb_lemma)
    return None


def _governed_by_nonactual_infinitive(
    reading: Reading, verb_idx: int, reg: Registry
) -> ClauseQualification | None:
    """'wants to sell 9 apples' / 'has to read 6 chapters' / 'is going to
    buy 5 apples' / 'is about to buy 5 apples' / 'stopped buying 5 apples' /
    'stopped Tom from buying 5 apples' / 'permitted Tom to take 4 apples' /
    'too tired to carry 5 boxes' / 'yet to buy 5 books' /
    'important for Tom to buy 5 books' / 'without/instead of/rather than buying
    5 books' — an embedded verb governed by a non-actual, counterfactual,
    prospective, conative, preventative, or interruption predicate returns its
    ClauseQualification so its counted object is preserved as QualifiedQuantity."""
    from .patterns import is_finite_verb_form

    units = reading.units
    verb = units[verb_idx]
    # Participial/gerund complement of an aspectual interruption, preventative,
    # or counterfactual/non-actual preposition or phrasal head
    if not is_finite_verb_form(verb.features.get("fold", ""), _lemma(verb), reg):
        p = verb_idx - 1
        while p >= 0 and units[p].sense() in {"adverb", "negator"}:
            p -= 1
        if (
            p >= 0
            and units[p].sense() == "verb"
            and reg.word_in_category(_lemma(units[p]), "nonactual_gerund_governor")
        ):
            return ClauseQualification("nonactual", _lemma(units[p]))
        # 1-token counterfactual/non-actual preposition before gerund
        # ("without buying 5 books", "instead of buying 5 books", "short of buying 5 books",
        # "apart from / besides / barring / excepting / saving buying 5 books")
        if p >= 0 and (
            reg.word_in_category(_lemma(units[p]), "nonactual_gerund_preposition")
            or reg.word_in_category(units[p].features.get("fold", ""), "nonactual_gerund_preposition")
        ):
            return ClauseQualification("counterfactual", _lemma(units[p]))
        # Negative proximity + proximity preposition before gerund
        # ("Tom is nowhere near having 5 apples")
        if (
            p >= 1
            and reg.word_in_category(_lemma(units[p]), "proximity_preposition")
            and reg.word_in_category(_lemma(units[p - 1]), "negative_proximity_adverb")
        ):
            return ClauseQualification("counterfactual", f"{_lemma(units[p - 1])} {_lemma(units[p])}")
        # 2-token counterfactual/non-actual phrasal head + prep/particle before gerund
        # ("rather than buying 5 books", "except for buying 5 books", "save for ...",
        # "close to buying 5 books", "far from buying 5 books", "opposed to ...", "averse to ...")
        if (
            p >= 1
            and units[p].sense() in {"preposition", "particle"}
            and any(
                reg.word_in_category(_lemma(units[p - 1]), cat)
                or reg.word_in_category(units[p - 1].features.get("fold", ""), cat)
                for cat in (
                    "nonactual_gerund_head",
                    "nonactual_gerund_adjective",
                    "nonactual_gerund_preposition",
                    "nonactual_gerund_verb_head",
                )
            )
        ):
            return ClauseQualification(
                "counterfactual",
                f"{units[p - 1].features.get('fold', _lemma(units[p - 1]))} {_lemma(units[p])}",
            )
        # Partial-completion progress ("Tom is halfway through reading 10 books")
        if (
            p >= 1
            and units[p].sense() == "preposition"
            and reg.word_in_category(_lemma(units[p - 1]), "partial_progress_adverb")
        ):
            return ClauseQualification("nonactual", f"{_lemma(units[p - 1])} {_lemma(units[p])}")
        # Intransitive preventative & prepositional non-actual gerund
        # ("Tom abstained/refrained from eating 3 cookies", "Tom balked at
        # buying 5 books", "Tom reneged on paying 20 dollars")
        if p >= 1 and units[p].sense() == "preposition":
            q = p - 1
            while q >= 0 and units[q].sense() in {"adverb", "negator"}:
                q -= 1
            if (
                q >= 0
                and units[q].sense() == "verb"
                and reg.word_in_category(_lemma(units[q]), "prepositional_nonactual_gerund_verb")
            ):
                return ClauseQualification("nonactual", _lemma(units[q]))
        # Transitive & passive preventative ("Mary stopped/kept/prevented Tom from buying 5 apples",
        # "Tom was prohibited/prevented/stopped from buying 5 books")
        if p >= 1 and reg.word_in_category(_lemma(units[p]), "from_source_preposition"):
            q = p - 1
            saw_obj = False
            while q >= 0 and units[q].sense() in {"article", "adjective", "noun", "name", "pronoun", "adverb"}:
                if units[q].sense() in {"noun", "name", "pronoun"}:
                    saw_obj = True
                q -= 1
            if (
                q >= 0
                and units[q].sense() == "verb"
                and reg.word_in_category(_lemma(units[q]), "preventative_from_verb")
            ):
                if saw_obj:
                    return ClauseQualification("counterfactual", _lemma(units[q]))
                r = q - 1
                while r >= 0 and units[r].sense() in {"adverb", "negator"}:
                    r -= 1
                if r >= 0 and reg.word_in_category(units[r].features.get("fold", ""), "copula"):
                    return ClauseQualification("counterfactual", _lemma(units[q]))
        # Intervening-NP non-actual gerund ("Mary feared Tom buying 5 books",
        # "Mary objected to Tom buying 5 books", "Mary stopped his buying 5 books",
        # "without Tom buying 5 books", "instead of Tom buying 5 books")
        if p >= 1 and units[p].sense() in {"noun", "name", "pronoun", "possessive"}:
            r = p
            while r >= 0 and units[r].sense() in {"article", "adjective", "noun", "name", "pronoun", "possessive"}:
                r -= 1
            while r >= 0 and units[r].sense() in {"adverb", "negator"}:
                r -= 1
            if r >= 0 and (
                reg.word_in_category(_lemma(units[r]), "nonactual_gerund_preposition")
                or reg.word_in_category(units[r].features.get("fold", ""), "nonactual_gerund_preposition")
            ):
                return ClauseQualification("counterfactual", _lemma(units[r]))
            if (
                r >= 1
                and units[r].sense() in {"preposition", "particle"}
                and any(
                    reg.word_in_category(_lemma(units[r - 1]), cat)
                    or reg.word_in_category(units[r - 1].features.get("fold", ""), cat)
                    for cat in (
                        "nonactual_gerund_head",
                        "nonactual_gerund_adjective",
                        "nonactual_gerund_preposition",
                        "nonactual_gerund_verb_head",
                    )
                )
            ):
                return ClauseQualification(
                    "counterfactual",
                    f"{units[r - 1].features.get('fold', _lemma(units[r - 1]))} {_lemma(units[r])}",
                )
            if (
                r >= 0
                and units[r].sense() == "verb"
                and reg.word_in_category(_lemma(units[r]), "nonactual_gerund_governor")
            ):
                return ClauseQualification("nonactual", _lemma(units[r]))
            if r >= 1 and units[r].sense() == "preposition":
                s = r - 1
                while s >= 0 and units[s].sense() in {"adverb", "negator"}:
                    s -= 1
                if (
                    s >= 0
                    and units[s].sense() == "verb"
                    and (
                        reg.word_in_category(_lemma(units[s]), "prepositional_nonactual_gerund_verb")
                        or (
                            reg.word_in_category(_lemma(units[r]), "from_source_preposition")
                            and reg.word_in_category(_lemma(units[s]), "preventative_from_verb")
                        )
                    )
                ):
                    return ClauseQualification("nonactual", _lemma(units[s]))
    # Deontic semi-modal ("Tom had better buy 5 books") & prospective multi-word
    # preposition ("Tom is due to buy 5 books")
    bm = verb_idx - 1
    while bm >= 0 and units[bm].sense() in {"adverb", "negator"}:
        if reg.word_in_category(_lemma(units[bm]), "semi_modal_better_adverb"):
            hv = bm - 1
            while hv >= 0 and units[hv].sense() in {"adverb", "negator"}:
                hv -= 1
            if hv >= 0 and reg.word_in_category(units[hv].features.get("fold", ""), "plain_have_state"):
                return ClauseQualification(
                    "nonactual",
                    f"{units[hv].features.get('fold', _lemma(units[hv]))} {_lemma(units[bm])}",
                )
        bm -= 1
    if bm >= 1 and reg.word_in_category(_lemma(units[bm]), "prospective_due_preposition"):
        hv = bm - 1
        while hv >= 0 and units[hv].sense() in {"adverb", "negator"}:
            hv -= 1
        if hv >= 0 and reg.word_in_category(units[hv].features.get("fold", ""), "copula"):
            return ClauseQualification("nonactual", _lemma(units[bm]))
    j = verb_idx - 1
    while j >= 0 and units[j].sense() in {"adverb", "negator"}:
        j -= 1
    if j < 1 or not reg.word_in_category(_lemma(units[j]), "infinitival_marker"):
        return None
    # Prospective "be yet to V" ("Tom is yet to buy 5 books") & dual-POS
    # predicative adjectives resolving as adverb after copula ("is sure to V")
    k_raw = j - 1
    while k_raw >= 0 and units[k_raw].sense() in {"adverb", "negator"}:
        if reg.word_in_category(_lemma(units[k_raw]), "yet_prospective_adverb"):
            hv = k_raw - 1
            while hv >= 0 and units[hv].sense() in {"adverb", "negator"}:
                hv -= 1
            if hv >= 0 and reg.word_in_category(units[hv].features.get("fold", ""), "copula"):
                return ClauseQualification("nonactual", _lemma(units[k_raw]))
        if reg.word_in_category(units[k_raw].features.get("fold", ""), "nonactual_infinitival_adjective"):
            hv = k_raw - 1
            while hv >= 0 and units[hv].sense() in {"adverb", "negator"}:
                hv -= 1
            if hv >= 0 and reg.word_in_category(units[hv].features.get("fold", ""), "copula"):
                return ClauseQualification("nonactual", units[k_raw].features.get("fold", _lemma(units[k_raw])))
        # Negative-implicative "too ADV to V" ("ran too slowly to catch 5 rabbits")
        if (
            k_raw >= 1
            and units[k_raw].sense() == "adverb"
            and reg.word_in_category(_lemma(units[k_raw - 1]), "excess_degree_adverb")
        ):
            return ClauseQualification(
                "counterfactual",
                f"{_lemma(units[k_raw - 1])} {_lemma(units[k_raw])}",
            )
        k_raw -= 1
    k = k_raw
    if k < 0:
        return None
    # Negative-implicative "too ADJ to V" ("Tom is too tired to carry 5 boxes")
    if (
        k >= 1
        and units[k].sense() == "adjective"
        and reg.word_in_category(_lemma(units[k - 1]), "excess_degree_adverb")
    ):
        return ClauseQualification("counterfactual", f"{_lemma(units[k - 1])} {_lemma(units[k])}")
    if _is_nonactual_infinitival_governor(units[k], reg):
        return ClauseQualification("nonactual", _lemma(units[k]))
    if units[k].sense() == "noun" and (
        reg.word_in_category(_lemma(units[k]), "nonactual_infinitival_noun")
        or reg.word_in_category(_lemma(units[k]), "clausal_nonfactive_noun")
    ):
        return ClauseQualification("nonactual", _lemma(units[k]))
    if (
        units[k].sense() in {"adjective", "verb"}
        and (
            reg.word_in_category(_lemma(units[k]), "nonactual_infinitival_adjective")
            or reg.word_in_category(units[k].features.get("fold", ""), "nonactual_infinitival_adjective")
        )
    ):
        return ClauseQualification("nonactual", units[k].features.get("fold", _lemma(units[k])))
    if units[k].sense() == "verb" and (
        reg.word_in_category(_lemma(units[k]), "object_control_nonactual_verb")
        or reg.word_in_category(_lemma(units[k]), "preventative_from_verb")
        or reg.word_in_category(_lemma(units[k]), "clausal_attitude_verb")
        or reg.word_in_category(_lemma(units[k]), "prospective_passive_infinitive_verb")
    ):
        m = k - 1
        while m >= 0 and units[m].sense() in {"adverb", "negator"}:
            m -= 1
        if m >= 0 and reg.word_in_category(units[m].features.get("fold", ""), "copula"):
            return ClauseQualification("nonactual", units[k].features.get("fold", _lemma(units[k])))
    # Object-control infinitive ("Mary permitted/requested/warned Tom to buy
    # 5 books", "Mary pleaded with Tom to give 5 dollars") & "for NP to V"
    # ("It is important/hard for Tom to buy 5 books", "Mary waited for Tom to buy 5 books")
    if units[k].sense() in {"noun", "name", "pronoun"}:
        m = k - 1
        while m >= 0 and units[m].sense() in {"article", "adjective", "noun", "name", "pronoun", "possessive"}:
            m -= 1
        for_prep = (
            m >= 0
            and reg.word_in_category(_lemma(units[m]), "for_infinitive_preposition")
        )
        if m >= 0 and units[m].sense() == "preposition":
            m -= 1
        if for_prep and m >= 0 and units[m].sense() in {"adjective", "adverb"}:
            c = m - 1
            while c >= 0 and units[c].sense() in {"adverb", "negator"}:
                c -= 1
            if c >= 0 and reg.word_in_category(units[c].features.get("fold", ""), "copula"):
                return ClauseQualification("nonactual", units[m].features.get("fold", _lemma(units[m])))
        while m >= 0 and units[m].sense() in {"adverb", "negator"}:
            m -= 1
        if for_prep and m >= 0:
            if units[m].sense() == "adjective":
                c = m - 1
                while c >= 0 and units[c].sense() in {"adverb", "negator"}:
                    c -= 1
                if c >= 0 and reg.word_in_category(units[c].features.get("fold", ""), "copula"):
                    return ClauseQualification("nonactual", _lemma(units[m]))
            if units[m].sense() == "verb" and (
                reg.word_in_category(_lemma(units[m]), "for_infinitive_governor_verb")
                or _is_nonactual_infinitival_governor(units[m], reg)
                or reg.word_in_category(_lemma(units[m]), "object_control_nonactual_verb")
            ):
                return ClauseQualification("nonactual", _lemma(units[m]))
            if units[m].sense() == "noun" and (
                reg.word_in_category(_lemma(units[m]), "nonactual_infinitival_noun")
                or reg.word_in_category(_lemma(units[m]), "clausal_nonfactive_noun")
            ):
                return ClauseQualification("nonactual", _lemma(units[m]))
        if (
            m >= 0
            and units[m].sense() == "verb"
            and reg.word_in_category(_lemma(units[m]), "object_control_nonactual_verb")
        ):
            return ClauseQualification("nonactual", _lemma(units[m]))
    # Copula + prospective preposition ("is about to buy")
    if reg.word_in_category(_lemma(units[k]), "prospective_preposition"):
        m = k - 1
        while m >= 0 and units[m].sense() in {"adverb", "negator"}:
            m -= 1
        if m >= 0 and reg.word_in_category(units[m].features.get("fold", ""), "copula"):
            return ClauseQualification("nonactual", _lemma(units[k]))
    return None


def _transfer_source_complement(
    reading: Reading, verb: Unit, dobj: Unit | None, reg: Registry
) -> tuple[Unit, Unit] | None:
    """Return `(from_prep, source_obj)` when an unconsumed inbound transfer or
    source-claim/withholding verb takes a referential `from`-source PP.
    Priced commercial purchases ('Mira buys 3 toys from Tova at $10 each')
    belong to the expenditure/price fold rather than bilateral unpriced
    inventory transfer."""
    if dobj is None or not (
        reg.word_in_category(_lemma(verb), "transfer_in_from_source")
        or reg.word_in_category(verb.features.get("fold", ""), "transfer_in_from_source")
        or reg.word_in_category(_lemma(verb), "source_claim_or_withhold_verb")
        or reg.word_in_category(verb.features.get("fold", ""), "source_claim_or_withhold_verb")
        or reg.word_in_category(_lemma(verb), "content_loss_verb")
        or reg.word_in_category(verb.features.get("fold", ""), "content_loss_verb")
        or reg.word_in_category(_lemma(verb), "acquire")
        or reg.word_in_category(verb.features.get("fold", ""), "acquire")
    ):
        return None
    if reg.word_in_category(_lemma(verb), "purchase") and (
        _price_each_value(reading, dobj, reg, stop_at_list_boundary=True) is not None
        or _flat_purchase_price(reading, dobj, reg) is not None
    ):
        return None
    for unit in reading.units:
        if unit.sense() != "preposition":
            continue
        if not reg.word_in_category(_lemma(unit), "from_source_preposition"):
            continue
        if _crosses_clause_boundary(reading, verb, unit):
            continue
        anchor = _bound(unit, "anchor")
        obj = _bound(unit, "object")
        if anchor not in (verb, dobj) or obj is None:
            continue
        if obj.sense() in {"name", "pronoun"} or (
            obj.sense() == "noun"
            and (
                reg.word_in_category(_lemma(obj), "animate")
                or (
                    reg.word_in_category(_lemma(obj), "quantity_container")
                    and (
                        reg.word_in_category(_lemma(verb), "content_loss_verb")
                        or reg.word_in_category(verb.features.get("fold", ""), "content_loss_verb")
                    )
                )
            )
        ):
            return unit, obj
    return None


def _has_transfer_source_complement(
    reading: Reading, verb: Unit, dobj: Unit | None, reg: Registry
) -> bool:
    return _transfer_source_complement(reading, verb, dobj, reg) is not None


_SCALAR_THRESHOLD_MEASURE_CATS = (
    "duration_measure",
    "length_measure",
    "length_unit",
    "mass_measure",
    "mass_unit",
    "volume_unit",
    "currency_unit",
)


def _preceded_by_nonexact_modifier(
    reading: Reading, verb: Unit, target: Unit, reg: Registry
) -> str | None:
    """'ran OVER 5 miles' / 'has ABOUT 10 apples' / 'an estimated 5 apples' /
    'upwards of 5 apples' / 'close to 5 apples' — inequality and approximation
    premodifiers before a counted noun express bounds or estimates, never exact
    quantities. Returns the non-exact marker string when matched, else None."""
    units = reading.units
    try:
        idx = units.index(target)
    except ValueError:
        return None
    if idx == 0:
        return None
    prev = units[idx - 1]
    prev_lemma = _lemma(prev)
    prev_fold = prev.features.get("fold", "")
    # Condensed leading qualifier on target itself ("an estimated 5 apples",
    # "at minimum 5 apples", "at maximum 5 apples")
    target_fold_parts = (target.features.get("fold") or "").split()
    target_head = target_fold_parts[0] if len(target_fold_parts) >= 2 else ""
    if target_head and reg.word_in_category(target_head, "epistemic_quantity_adjective"):
        return target_head
    if (
        target_head
        and reg.word_in_category(prev_lemma, "at_bound_preposition")
        and reg.word_in_category(target_head, "quantity_extremum_noun")
    ):
        return f"{prev_lemma} {target_head}"
    if reg.word_in_category(prev_lemma, "approximation_marker") or reg.word_in_category(
        prev_lemma, "approximation_adverb"
    ) or reg.word_in_category(prev_fold, "pre_number_approx_preposition"):
        return prev_fold or prev_lemma
    # Pre-nominal epistemic/approximative adjective ("an estimated 5 apples",
    # "an approximate 5 apples", "a projected/reported/alleged/expected 5 apples")
    if prev.sense() == "adjective" and (
        reg.word_in_category(prev_lemma, "epistemic_quantity_adjective")
        or reg.word_in_category(prev_fold, "epistemic_quantity_adjective")
    ):
        return prev_fold or prev_lemma
    # Bare indefinite approximator directly before a numeral ("some 5 apples")
    if prev.sense() == "quantifier" and reg.word_in_category(prev_fold, "approx_indefinite_quantifier"):
        return prev_fold
    # Two-token non-exact quantity bounds immediately before the counted noun:
    # "at least 5 books", "at most 5 books", "at minimum/maximum 5 books",
    # "more than 5 books", "less than 6 apples", "fewer than 8 coins",
    # "up to 5 boxes", "upwards/downwards of 5", "close to 5", "shy/short of 5".
    if idx >= 2:
        prev2 = units[idx - 2]
        prev2_lemma = _lemma(prev2)
        prev2_fold = prev2.features.get("fold", "")
        if reg.word_in_category(prev2_lemma, "at_bound_preposition") and (
            reg.word_in_category(prev_lemma, "quantity_extremum_marker")
            or reg.word_in_category(prev_lemma, "quantity_extremum_noun")
        ):
            return f"{prev2_lemma} {prev_lemma}"
        if (
            reg.word_in_category(prev2_lemma, "quantity_bound_comparative")
            and reg.word_in_category(prev_lemma, "relational_marker")
        ):
            return f"{prev2_lemma} {prev_lemma}"
        if (
            reg.word_in_category(prev2_lemma, "upper_bound_particle")
            and reg.word_in_category(prev_lemma, "infinitival_marker")
        ):
            return f"{prev2_lemma} {prev_lemma}"
        if prev.sense() == "preposition" and (
            reg.word_in_category(prev2_lemma, "pre_number_approx_head")
            or reg.word_in_category(prev2_fold, "pre_number_approx_head")
            or reg.word_in_category(prev2_lemma, "pre_number_approx_adjective")
            or reg.word_in_category(prev2_fold, "pre_number_approx_adjective")
        ):
            return f"{prev2_fold or prev2_lemma} {prev_lemma}"
    # Three-token equative / idiomatic bounds immediately before the counted noun:
    # "as many/few/much/little as 5", "more or less 5".
    if idx >= 3:
        prev3_lemma = _lemma(units[idx - 3])
        prev2_lemma = _lemma(units[idx - 2])
        if (
            reg.word_in_category(prev3_lemma, "equative_marker")
            and (
                reg.word_in_category(prev2_lemma, "equative_bound_quantifier")
                or reg.word_in_category(prev2_lemma, "equative_bound_interrogative")
            )
            and reg.word_in_category(prev_lemma, "equative_marker")
        ):
            return f"{prev3_lemma} {prev2_lemma} {prev_lemma}"
        if (
            reg.word_in_category(prev3_lemma, "quantity_bound_comparative")
            and reg.word_in_category(prev2_lemma, "disjunctive_conjunction")
            and reg.word_in_category(prev_lemma, "quantity_bound_comparative")
        ):
            return f"{prev3_lemma} {prev2_lemma} {prev_lemma}"
    verb_lemma = _lemma(verb)
    is_spatial_motion = (
        reg.word_in_category(verb_lemma, "spatial_motion_verb")
        or reg.word_in_category(verb_lemma, "motion")
        or reg.word_in_category(verb_lemma, "manner_compatible_verb")
    )
    if (
        (
            reg.word_in_category(prev_lemma, "temporal_approximate_preposition")
            or reg.word_in_category(prev_lemma, "proximity_preposition")
        )
        and not is_spatial_motion
    ):
        return prev_lemma
    if reg.word_in_category(prev_lemma, "threshold_operator"):
        if not is_spatial_motion:
            return prev_lemma
        target_lemma = _lemma(target)
        if any(
            reg.word_in_category(target_lemma, cat)
            for cat in _SCALAR_THRESHOLD_MEASURE_CATS
        ):
            return prev_lemma
    return None


def _followed_by_nonexact_modifier(
    reading: Reading, target: Unit, reg: Registry
) -> str | None:
    """Post-nominal non-exact quantity bounds immediately after a counted noun:
    '5 apples or more/less/fewer', '5 apples at least/most', '5 apples at a
    minimum/maximum', '5 apples tops', '5 apples give or take [1]'."""
    units = reading.units
    try:
        idx = units.index(target)
    except ValueError:
        return None
    nxt = idx + 1
    if nxt < len(units) and units[nxt].surface == ",":
        nxt += 1
    if nxt >= len(units):
        return None
    u1 = units[nxt]
    l1 = _lemma(u1)
    f1 = u1.features.get("fold", "")
    # "5 apples tops" (plural/s-surface only, never singular "top")
    if (
        reg.word_in_category(l1, "postnominal_bound_noun")
        and u1.surface.lower() != l1
        and (nxt + 1 >= len(units) or units[nxt + 1].surface in (".", "?", "!", ";", ","))
    ):
        return f1 or l1
    # "5 apples or more / or less / or fewer"
    if (
        nxt + 1 < len(units)
        and reg.word_in_category(l1, "disjunctive_conjunction")
        and reg.word_in_category(_lemma(units[nxt + 1]), "quantity_bound_comparative")
    ):
        return f"{l1} {_lemma(units[nxt + 1])}"
    # "5 apples at least / at most / at minimum / at maximum / at a minimum / at a maximum"
    if reg.word_in_category(l1, "at_bound_preposition"):
        k = nxt + 1
        parts = [l1]
        if k < len(units) and units[k].sense() == "article":
            parts.append(units[k].features.get("fold", units[k].surface.lower()))
            k += 1
        if k < len(units) and (
            reg.word_in_category(_lemma(units[k]), "quantity_extremum_marker")
            or reg.word_in_category(_lemma(units[k]), "quantity_extremum_noun")
        ):
            parts.append(_lemma(units[k]))
            return " ".join(parts)
    # "5 apples give or take [1]"
    if (
        nxt + 2 < len(units)
        and reg.word_in_category(l1, "give_approx_verb")
        and reg.word_in_category(_lemma(units[nxt + 1]), "disjunctive_conjunction")
        and reg.word_in_category(_lemma(units[nxt + 2]), "take_approx_verb")
    ):
        return f"{l1} {_lemma(units[nxt + 1])} {_lemma(units[nxt + 2])}"
    return None


def _in_clausal_disjunction(reading: Reading, reg: Registry) -> ClauseQualification | None:
    """'Either Tom bought 5 apples or Mary bought 3 apples.' / 'Tom bought 5
    apples or Mary bought 3 apples.' — a top-level disjunctive conjunction
    joining two finite clauses makes neither disjunct an unconditional fact."""
    units = reading.units
    for i, u in enumerate(units):
        if not reg.word_in_category(_lemma(u), "disjunctive_conjunction"):
            continue
        # Skip "give or take" and "more or less" approximators (handled above)
        if (
            i > 0
            and i + 1 < len(units)
            and (
                (
                    reg.word_in_category(_lemma(units[i - 1]), "give_approx_verb")
                    and reg.word_in_category(_lemma(units[i + 1]), "take_approx_verb")
                )
                or (
                    reg.word_in_category(_lemma(units[i - 1]), "quantity_bound_comparative")
                    and reg.word_in_category(_lemma(units[i + 1]), "quantity_bound_comparative")
                )
            )
        ):
            continue
        has_left_verb = any(x.sense() == "verb" for x in units[:i])
        has_right_verb = any(x.sense() == "verb" for x in units[i + 1:])
        if has_left_verb and has_right_verb:
            return ClauseQualification("disjunctive", _lemma(u))
    return None


def _separated_by_additional_marker(
    reading: Reading, value_unit: Unit, target: Unit, reg: Registry
) -> bool:
    """Whether a `batch_additional_marker` ("more") lies between `value_unit`
    and `target` ("5 more apples"). Event verbs with declared polarity
    ("got 5 more apples", "bought 5 more apples") legitimately fold that
    count as an additive event; state verbs ("Mary has 5 more apples")
    describe an elided comparison standard and must not fold 5 as a total."""
    units = reading.units
    try:
        lo = units.index(value_unit)
        hi = units.index(target)
    except ValueError:
        return False
    return any(
        u.sense() == "comparative"
        and reg.word_in_category(_lemma(u), "batch_additional_marker")
        for u in units[lo + 1 : hi]
    )


def _in_attitude_complement(
    reading: Reading, verb_idx: int, reg: Registry
) -> ClauseQualification | None:
    """'Mary said THAT Tom has 6 apples' / 'Assume Tom has 5 apples' /
    'It is possible Tom bought 5 books' / 'The claim that Tom bought 5 books' —
    an embedded clause governed by an attitude, mandative, reporting, epistemic
    adjective, or propositional noun predicate returns its ClauseQualification."""
    units = reading.units
    comp_idx = None
    for i in range(verb_idx - 1, -1, -1):
        if units[i].sense() == "complementizer" or reg.word_in_category(
            _lemma(units[i]), "interrogative_complementizer"
        ):
            comp_idx = i
            break
        if units[i].surface in (".", "?", "!", ";"):
            return None
    if comp_idx is None:
        # Zero-that complementizer deletion ("Mary said Tom has 5 apples.",
        # "Assume Tom has 5 apples.", "It is possible Tom bought 5 books.")
        seen_subject = False
        for i in range(verb_idx - 1, -1, -1):
            u = units[i]
            if u.surface in (".", "?", "!", ";", ","):
                return None
            if u.sense() in {"verb", "imperative"}:
                if not seen_subject:
                    return None
                if (
                    reg.word_in_category(_lemma(u), "epistemic_appearance_verb")
                    and _speaker_for_verb(u) is None
                ):
                    return ClauseQualification("epistemic", _lemma(u))
                if (
                    reg.word_in_category(_lemma(u), "clausal_attitude_verb")
                    or reg.word_in_category(u.features.get("fold", ""), "clausal_attitude_verb")
                ):
                    if u.sense() == "imperative":
                        return ClauseQualification("conditional", _lemma(u))
                    return ClauseQualification("attributed", _lemma(u), speaker=_speaker_for_verb(u))
                if reg.word_in_category(_lemma(u), "epistemic_appearance_verb"):
                    return ClauseQualification("epistemic", _lemma(u))
                return None
            if (
                seen_subject
                and u.sense() == "adjective"
                and reg.word_in_category(_lemma(u), "clausal_nonfactive_adjective")
            ):
                c = i - 1
                while c >= 0 and units[c].sense() in {"adverb", "negator"}:
                    c -= 1
                if c >= 0 and reg.word_in_category(units[c].features.get("fold", ""), "copula"):
                    return ClauseQualification("epistemic", _lemma(u))
            if u.sense() in {"name", "pronoun", "noun", "article", "determiner", "adjective", "possessive"}:
                seen_subject = True
                continue
            return None
        return None
    # An interrogative complementizer ("asked whether Tom bought 5 apples",
    # "Whether Tom bought 5 books is unknown.") always introduces an embedded
    # polar question, never an asserted fact.
    if reg.word_in_category(_lemma(units[comp_idx]), "interrogative_complementizer"):
        return ClauseQualification("epistemic", _lemma(units[comp_idx]))
    if comp_idx == 0:
        return None
    # Scan back inside the matrix clause preceding the complementizer for its
    # governing verb, propositional noun, or truth-negating/epistemic adjective.
    for i in range(comp_idx - 1, -1, -1):
        u = units[i]
        if u.surface in (".", "?", "!", ";", ","):
            return None
        if u.sense() == "adjective" and reg.word_in_category(_lemma(u), "clausal_nonfactive_adjective"):
            return ClauseQualification("epistemic", _lemma(u))
        if u.sense() == "noun" and reg.word_in_category(_lemma(u), "clausal_nonfactive_noun"):
            return ClauseQualification("epistemic", _lemma(u), speaker=_owner(u))
        if u.sense() in {"verb", "imperative"}:
            u_lemma = _lemma(u)
            u_fold = u.features.get("fold", "")
            if (
                reg.word_in_category(u_lemma, "epistemic_appearance_verb")
                and _speaker_for_verb(u) is None
            ):
                return ClauseQualification("epistemic", u_lemma)
            if (
                reg.word_in_category(u_lemma, "clausal_attitude_verb")
                or reg.word_in_category(u_fold, "clausal_attitude_verb")
                or reg.word_in_category(u_lemma, "reporting_that_verb")
                or reg.word_in_category(u_fold, "reporting_that_verb")
            ):
                if u.sense() == "imperative":
                    return ClauseQualification("conditional", u_lemma)
                return ClauseQualification("attributed", u_lemma, speaker=_speaker_for_verb(u))
            if (
                reg.word_in_category(u_lemma, "object_control_nonactual_verb")
                or reg.word_in_category(u_fold, "object_control_nonactual_verb")
                or _is_nonactual_infinitival_governor(u, reg)
            ):
                return ClauseQualification("nonactual", u_lemma, speaker=_speaker_for_verb(u))
            if (
                reg.word_in_category(u_fold, "copula")
                or reg.word_in_category(u_lemma, "story_idiom_verb")
            ):
                # Propositional subject + copula/story idiom immediately before
                # the complementizer ("Word is that ...", "Rumor is that ...",
                # "The story goes that ..."), without crossing into an earlier clause.
                if i == comp_idx - 1:
                    k_subj = i - 1
                    while k_subj >= 0 and units[k_subj].sense() in {"adverb", "negator"}:
                        k_subj -= 1
                    if (
                        k_subj >= 0
                        and units[k_subj].sense() == "noun"
                        and reg.word_in_category(_lemma(units[k_subj]), "clausal_nonfactive_noun")
                    ):
                        return ClauseQualification("epistemic", _lemma(units[k_subj]), speaker=_owner(units[k_subj]))
                return None
            return None
    return None


def _in_free_relative_scope(
    reading: Reading, verb_idx: int, reg: Registry
) -> bool:
    """'Whoever/Whomsoever/Whoso Tom meets buys 5 books.' — a sentence opened
    by a free-relative pronoun has an arbitrary quantified referent as its head;
    the fallback fold must not attribute a counted event to an embedded name."""
    units = reading.units
    if not units or verb_idx == 0:
        return False
    first = units[0]
    return (
        first.sense() == "pronoun"
        and reg.word_in_category(first.features.get("fold", ""), "free_relative_pronoun")
    )


def _in_speaker_attribution_scope(
    reading: Reading, verb_idx: int, reg: Registry
) -> ClauseQualification | None:
    """'According to Mary, Tom has 6 apples.' / 'As Mary claimed, Tom bought
    5 books.' / 'In Mary's opinion, Tom has 6 apples.' / 'Tom has 5 apples,
    Mary claimed.' — a speaker-attributed preface or trailing parenthetical
    scopes the clause as a reported claim rather than an unattributed truth."""
    units = reading.units
    # Trailing / sentence-final or direct-quote speaker attribution:
    # 'Tom has 5 apples, Mary claimed.' / '"Tom bought 5 apples," Mary said.'
    for i in range(verb_idx + 1, len(units)):
        if units[i].surface != ",":
            continue
        tail = [
            u for u in units[i + 1:]
            if u.surface not in (".", "?", "!", ";", '"', "'", "”", "“")
        ]
        if len(tail) < 2:
            continue
        spk_u = None
        att_u = None
        for idx_t, tu in enumerate(tail):
            if spk_u is None and (tu.sense() == "name" or reg.word_in_category(_lemma(tu), "person")):
                spk_u = tu
            elif spk_u is not None and tu.sense() == "verb" and (
                reg.word_in_category(_lemma(tu), "clausal_attitude_verb")
                or reg.word_in_category(tu.features.get("fold", ""), "clausal_attitude_verb")
                or reg.word_in_category(_lemma(tu), "reporting_that_verb")
                or reg.word_in_category(tu.features.get("fold", ""), "reporting_that_verb")
            ):
                if idx_t == len(tail) - 1 and _bound(tu, "dobj") is None:
                    att_u = tu
                    break
        if spk_u is not None and att_u is not None:
            return ClauseQualification("attributed", _lemma(att_u), speaker=_lemma(spk_u))
    if verb_idx <= 1:
        return None
    first = units[0]
    if reg.word_in_category(_lemma(first), "evidence_attribution_preposition"):
        # Require a referential speaker (name or animate/person), never an
        # observation record ('her survey').
        j = 1
        while j < verb_idx and units[j].sense() in {"article", "adjective"}:
            j += 1
        if j < verb_idx:
            cand = units[j]
            if cand.sense() == "pronoun" and j + 1 < verb_idx and reg.word_in_category(_lemma(units[j + 1]), "observation_record"):
                return None
            if reg.word_in_category(_lemma(cand), "observation_record"):
                return None
            if cand.sense() == "name" or reg.word_in_category(_lemma(cand), "person"):
                return ClauseQualification("attributed", _lemma(first), speaker=_lemma(cand))
    # Evidential speaker-perspective PP: "In Mary's opinion/view/judgment, ...",
    # "To Mary's knowledge, ...", "From Mary's perspective/standpoint, ..."
    if reg.word_in_category(_lemma(first), "perspective_intro_preposition"):
        comma_idx = None
        for i in range(1, verb_idx):
            if units[i].surface == ",":
                comma_idx = i
                break
        if comma_idx is not None and comma_idx >= 2:
            head = units[comma_idx - 1]
            if head.sense() == "noun" and reg.word_in_category(_lemma(head), "epistemic_perspective_noun"):
                speaker = _owner(head)
                if speaker is None and comma_idx >= 3 and units[comma_idx - 2].sense() == "pronoun":
                    ref = _bound(units[comma_idx - 2], "refers")
                    if ref is not None:
                        speaker = _lemma(ref)
                if speaker is not None:
                    return ClauseQualification("attributed", _lemma(head), speaker=speaker)
    if reg.word_in_category(_lemma(first), "as_attribution_subordinator"):
        comma_idx = None
        for i in range(1, verb_idx):
            if units[i].surface == ",":
                comma_idx = i
                break
        if comma_idx is not None and comma_idx >= 3:
            speaker_unit = next(
                (u for u in units[1:comma_idx] if u.sense() == "name" or reg.word_in_category(_lemma(u), "person")),
                None,
            )
            attitude_unit = next(
                (
                    u for u in units[1:comma_idx]
                    if u.sense() == "verb" and (
                        reg.word_in_category(_lemma(u), "clausal_attitude_verb")
                        or reg.word_in_category(u.features.get("fold", ""), "clausal_attitude_verb")
                    )
                ),
                None,
            )
            if speaker_unit is not None and attitude_unit is not None:
                return ClauseQualification("attributed", _lemma(attitude_unit), speaker=_lemma(speaker_unit))
    return None


def _followed_by_comparative(reading: Reading, noun: Unit, reg: Registry) -> bool:
    """'7 years OLDER than Jessica' — a counted measure immediately followed by a
    DIMENSION or AGE comparative ('older'/'younger'/'taller'/'longer'/...) is a
    comparative DIFFERENCE (an offset relation), never an absolute holding of the
    subject. The general comparative rules emit the Relation when they match;
    where they don't — e.g. the comparative sits in a GAPPED conjoined clause
    ('James is a brother and is 7 years older than Jessica'), which the
    subject-gapping fix now binds a real subject to — the fold must still not mint
    a bogus absolute Quantity ('7 years') from the difference. A safe DECLINE.

    Scoped to age_comparative/dimension_comparative — the families that actually
    form a 'N UNIT COMP than Y' magnitude difference — NEVER a general comparative
    ('5 apples FASTER than Mia' is a spurious manner comparative that must leave
    the ordinary '5 apples' fold intact; tests/test_dimensional_comparisons_and_measurements.py)."""
    units = reading.units
    try:
        i = units.index(noun)
    except ValueError:
        return False
    j = i + 1
    if j >= len(units) or units[j].sense() != "comparative":
        return False
    word = units[j].features.get("lemma", units[j].features.get("fold", units[j].surface.lower()))
    if reg.word_in_category(word, "age_comparative") or reg.word_in_category(
        word, "dimension_comparative"
    ):
        return True
    # "9 apples more than Bob" — a postfix comparative difference, never an
    # absolute holding of 9 apples.
    if (
        reg.word_in_category(word, "quantity_delta")
        and j + 1 < len(units)
        and reg.word_in_category(_lemma(units[j + 1]), "relational_marker")
    ):
        return True
    return False


def _is_comparison_object(reading: Reading, verb_index: int, noun: Unit, reg: Registry) -> bool:
    """An uncounted object inside a quantity comparison is not an independent fact.

    If no rule accepts the comparison, dropping the standard would turn
    "as many items as ..." or "more items than ..." into bare possession.
    """
    units = reading.units
    # The object binding may even have skipped an unknown item and landed
    # on the standard. Look back only within this verb's own clause.
    for i in range(units.index(noun) - 1, verb_index, -1):
        if units[i].sense() in {"verb", "punct", "conjunction", "complementizer"}:
            break
        modifier = _lemma(units[i])
        delta = reg.word_in_category(modifier, "quantity_delta")
        paired = (units[i - 1].sense() == "particle"
                  and reg.word_in_category(modifier, "adnominal_quantity_word"))
        if not (delta or paired):
            continue
        j = i + 1
        while j < len(units) and units[j].sense() in {"adjective", "noun", None}:
            j += 1
        if j > i + 1 and j < len(units) and units[j].sense() == "particle":
            marker = _lemma(units[j])
            return ((delta and reg.word_in_category(marker, "relational_marker"))
                    or (paired and _lemma(units[i - 1]) == marker))
    return False


def _has_distributive_determiner(reading: Reading, noun: Unit) -> bool:
    """'Each pen costs $3' — a quantifier ('each'/'every'/...) whose own
    `collection` obligation resolves to THIS noun is a distributive
    determiner scoped over it, structurally identical to the trailing
    '$3 each' shape _is_rate already recognizes (same sense gate, opposite
    side of the noun). Reverse lookup mirrors `_negated`'s pattern: scan
    every unit's obligations for one bound TO this target, since the
    quantifier -> collection edge only runs quantifier-to-noun, never
    noun-to-quantifier."""
    for unit in reading.units:
        if _bound(unit, "collection") is noun:
            return True
    return False


def _has_indefinite_singular_determiner(reading: Reading, noun: Unit, reg: Registry) -> bool:
    """'A book costs $5' (mining candidate generic-unit-price-premises) —
    an indefinite article ('a'/'an', the `indefinite_article` category)
    immediately to the left of an UNCOUNTED SINGULAR noun (crossing only
    adjectives, mirroring `_article_licenses_noun`'s scan) is itself a
    per-unit generic price signal: there is no trailing 'each'/distributive
    determiner to detect in this shape at all, the article IS the
    evidence. A PLURAL bare noun ('Eggs cost $2', no article at all) or a
    definite article ('The book costs $5' — a specific referent, a
    separate and more ambiguous class) never qualifies — this stays
    exactly as narrow as the proven minimal pair."""
    if noun.features.get("value_kind") == "count":
        return False
    if noun.features.get("number") == "plural":
        return False
    units = reading.units
    try:
        idx = units.index(noun)
    except ValueError:
        return False
    for prev in reversed(units[:idx]):
        sense = prev.sense()
        if sense == "adjective":
            continue
        if sense == "article":
            return reg.word_in_category(_lemma(prev), "indefinite_article")
        return False
    return False


def _relative_clause_each_price(
    reading: Reading, counted: Unit, reg: Registry
) -> float | None:
    """'5 toys WHICH EACH cost $3' (mining candidate generic-unit-price-
    premises) — the mirror ORDER of `_price_each_value`'s '$PRICE each'
    scan: there, a currency noun is followed by the distributive 'each';
    here 'each' FLOATS immediately before the price_verb itself, ahead of
    the price, so that forward scan (which gives up the instant it meets
    a quantifier with no price seen yet) never reaches the number. A
    dedicated, narrow flat scan starting right after the purchased item:
    an optional relative marker ('which', the `wh_which` sense — 'that'
    is a COMPLEMENTIZER and is deliberately excluded, see below), then a
    bare 'each'/'every' quantifier, then a registered price_verb, then a
    currency-valued counted noun — returns that noun's value, else None
    for anything that doesn't match this exact shape (the ordinary
    trailing-each form is already handled by `_price_each_value`/
    `_is_rate` and never reaches here since THIS shape requires the
    quantifier to come BEFORE the verb, not after the price).

    'that' is excluded on purpose, not merely unimplemented: unlike
    'which' (no lexicon role, invisible to subject-binding), 'that' is a
    genuine clause-boundary sense that ALSO feeds sense disambiguation —
    a restrictive relative clause built on 'that' makes the price_verb's
    own subject obligation permanently unmet, which tips coverage
    arbitration into reading the verb as a NOUN instead (merged with its
    following value by condense's compound pass) before this fold ever
    runs. Recognizing that shape needs a disambiguation-stage fix, a
    materially larger and riskier change than this narrow token scan —
    left for a future increment rather than forced here."""
    units = reading.units
    try:
        i = units.index(counted)
    except ValueError:
        return None
    j = i + 1
    if j < len(units) and units[j].sense() == "wh_which":
        j += 1
    if j >= len(units) or units[j].sense() != "quantifier":
        return None
    j += 1
    if j >= len(units) or units[j].sense() != "verb":
        return None
    if not reg.word_in_category(_lemma(units[j]), "price_verb"):
        return None
    j += 1
    if (
        j < len(units)
        and units[j].sense() == "noun"
        and units[j].features.get("value_kind") == "count"
        and reg.unit_in_category(units[j], "currency")
    ):
        return float(units[j].features["value"])
    return None


def _relative_clause_distributive_price(reading: Reading, subject: Unit, verb: Unit) -> bool:
    """'5 toys THAT EACH cost $3' (mining candidate that-relative-clause-
    binding) — the floating-'each' twin of `_has_distributive_determiner`
    for a price_verb whose SUBJECT is bound across a restrictive 'that'-
    relative clause (obligations.py's `_relative_clause_subject_
    antecedent`, which lets `subject` reach `verb` at all). A quantifier's
    own `collection` obligation is direction=right ONLY (a quantifier
    "ranges over" what follows it — "each STUDENT"), so 'each' floating
    immediately after 'that' and before the verb can never bind its
    collection back to the antecedent the way subject now can; widening
    `collection`'s candidate search globally to allow leftward binding
    would touch every quantifier in the corpus, so this stays a narrow,
    local token check instead — mirroring `_relative_clause_subject_
    antecedent`'s own adjacency gate rather than widening a shared scan
    (the increment-11 lesson).

    True only for the exact shape 'NOUN that (each|every) VERB' with
    `verb` the immediate next token after the quantifier — never a looser
    scan, and never anything but the antecedent noun ALREADY the verb's
    bound subject (callers pass their own `subject`/`verb`, so this can
    only confirm a binding that already exists, not create a new one)."""
    units = reading.units
    try:
        idx = units.index(subject)
    except ValueError:
        return False
    if idx + 1 >= len(units) or units[idx + 1].sense() != "complementizer":
        return False
    j = idx + 2
    if j >= len(units) or units[j].sense() != "quantifier":
        return False
    j += 1
    return j < len(units) and units[j].uid == verb.uid


def _is_measure_unit(noun: Unit, reg: Registry) -> bool:
    """A noun naming a KNOWN physical measure unit — one side of a
    `reg.conversions` pair (pound, gallon, ounce, ...; both directions are
    stored, so membership on either side is enough). Data-driven — never a
    Python word list; a made-up container noun ('box', 'bag') is never a
    member and stays out of scope for `_measure_partitive_anchor`.
    DELEGATED to the shared dimensional algebra (`dimensions.is_measure_unit`);
    this wrapper keeps the Unit-shaped signature its two call sites use."""
    from .dimensions import is_measure_unit

    return is_measure_unit(reg, _lemma(noun))


def _measure_partitive_anchor(reading: Reading, subject: Unit, reg: Registry) -> Unit | None:
    """'A pound of coffee beans costs $2.50' / '4 pounds of coffee beans
    cost $10 each' — a price_verb's subject binds (via the existing 'of'
    preposition's object obligation) to the ITEM noun, the same convenient
    resolution any partitive 'of' phrase already produces. But the price is
    stated PER the MEASURE noun the 'of' phrase anchors to ('pound'), not
    per item — the Price fact must be keyed on that measure so
    `_purchase_total`'s item-noun match (which already keys the purchase
    Quantity by the SAME measure noun — 'Jasmine bought 4 pounds of coffee
    beans' folds to measure='pound', unwidened since increment 10) finds
    it. Returns the anchor noun when a `partitive`-category preposition's
    object is exactly `subject` and its anchor names a known measure unit
    (`_is_measure_unit`) — never a made-up container noun, which stays a
    separate, ambiguous class out of scope here."""
    for unit in reading.units:
        if not reg.word_in_category(_lemma(unit), "partitive"):
            continue
        if _bound(unit, "object") is not subject:
            continue
        anchor = _bound(unit, "anchor")
        if anchor is not None and anchor.sense() == "noun" and _is_measure_unit(anchor, reg):
            return anchor
    return None


def _observed_axis(reading: Reading, amount: Unit, reg: Registry) -> str | None:
    """Keep the local dimension on a counted complement in a larger clause."""
    if not reg.word_in_category(_lemma(amount), "length_measure"):
        return None
    return next((_lemma(unit) for unit in reading.iter_units()
                 if unit.span[0] == amount.span[1] + 1
                 and reg.word_in_category(_lemma(unit), "linear_axis_adjective")), None)


def _measure_substance(reading: Reading, measure_unit: Unit, reg: Registry) -> str | None:
    """'3 kilograms OF MEAT' — the SUBSTANCE named by a partitive 'of'
    phrase anchored on `measure_unit` (mining candidate
    partitive-measure-ask-slot). The mirror-image walk of
    `_measure_partitive_anchor` above: that resolves the MEASURE from a
    known SUBSTANCE subject (the price-per-measure shape); this resolves
    the SUBSTANCE from a MEASURE noun a Quantity is already about to key
    on, via the SAME `partitive`-category preposition's anchor (left) /
    object (right) obligations — no new grammar, no new obligation, purely
    a second read of the identical structural fact.
    Used ONLY as a `measure_qualifier` fallback (below, at every existing
    `_qualifier(dobj)`/`_qualifier(item)` call site that feeds
    `measure_qualifier=`), so a partitive-tail ask's decline-safety guard
    (answer.py's `_measure_substance_guard`) can tell whether more than one
    substance is attested for the SAME measure noun in this document — the
    exact discipline `_qualifier`/`measure_qualifier` already established
    for adjective-qualified measures ("12 white marbles" vs "6 blue
    marbles", mining candidate qualified-measure-keys), one more surface
    realization of "the measure noun carries an identifying modifier"
    reusing the SAME field rather than a new one. Never touches `measure`
    itself (identity stays the bare lemma everywhere it already worked);
    returns None absent a partitive 'of' phrase anchored here, so every
    non-partitive call site is unaffected."""
    content = _partitive_content_unit(reading, measure_unit, reg)
    return _lemma(content) if content is not None else None


def _partitive_content_unit(reading: Reading, measure_unit: Unit, reg: Registry) -> Unit | None:
    """Reuse the reader's explicit anchor/object link; never split a fact key."""
    for unit in reading.units:
        if not reg.word_in_category(_lemma(unit), "partitive"):
            continue
        if _bound(unit, "anchor") is not measure_unit:
            continue
        obj = _bound(unit, "object")
        if obj is not None and obj.sense() == "noun":
            return obj
    return None


def _licensed_material(amount: Unit, content: Unit, reg: Registry) -> bool:
    """A physical unit needs a compatible substance even on the generic path."""
    if reg.unit_in_category(amount, "length_unit"):
        return reg.unit_in_category(content, "length_measurable_material")
    if reg.unit_in_category(amount, "resource_measure_unit"):
        return (reg.partitive_applies_to(_lemma(amount), _lemma(content))
                or (reg.unit_in_category(amount, "volume_measure")
                    and reg.unit_in_category(content, "volumetric_material")))
    return True


def _scoped_amount(reading: Reading, verb: Unit, amount: Unit, reg: Registry) -> bool:
    """Operands whose role the generic direct-object fold cannot preserve."""
    if amount.features.get("value_kind") != "count":
        return False
    units = reading.units
    index = units.index(amount)
    if reg.word_in_category(_lemma(amount), "duration_measure") and any(
        _bound(prep, "object") is amount
        and _bound(prep, "anchor") is verb
        and reg.word_in_category(_lemma(prep), "temporal_duration_preposition")
        for prep in units[:index]
    ):
        return True
    if reg.word_in_category(_lemma(amount), "currency_measure") and reg.word_in_category(
        _lemma(verb), "spend_verb"
    ):
        modifiers = list(amount.features.get("attributes", ()))
        if index:
            modifiers.append(_lemma(units[index - 1]))
        if any(reg.word_in_category(m, "supplemental_amount_attribute") for m in modifiers):
            return True
    content = _partitive_content_unit(reading, amount, reg)
    if content is None:
        return False
    # The denominator follows the entire measured noun phrase, not its head.
    tail = units[units.index(content) + 1:]
    if tail and tail[0].sense() == "rate":
        return True
    return not _licensed_material(amount, content, reg)


def _partitive_reference_fields(reading: Reading, measure_unit: Unit, reg: Registry) -> dict:
    content = _partitive_content_unit(reading, measure_unit, reg)
    if content is None:
        return {}
    return {"measure_ref": reference_from_unit(measure_unit),
            "content_ref": reference_from_unit(content)}


def _negated(reading: Reading, verb: Unit, reg: Registry | None = None) -> bool:
    for unit in reading.units:
        for ob in unit.obligations():
            if ob.need == "negates" and ob.met and ob.target is verb:
                return True
    if reg is not None:
        units = reading.units
        try:
            v_idx = units.index(verb)
        except ValueError:
            return False
        for i in range(max(0, v_idx - 3), v_idx - 1):
            if (
                reg.word_in_category(units[i].features.get("fold", ""), "no_longer_first_marker")
                and reg.word_in_category(units[i + 1].features.get("fold", ""), "ceased_state_comparative")
            ):
                return True
    return False


def _clause_negated(reading: Reading, verb: Unit, reg: Registry) -> bool:
    """A negation-category token ('not', 'never', ...) in the SAME CLAUSE as
    `verb` means the verb's event/holding did not happen as the sentence's
    surface count states it — the Quantity fold declines this verb's
    contribution rather than fold a negated number as a real holding
    ("Tom does NOT have 5 apples" must not commit 5.0; the `negates`
    obligation above only covers the copula shape 'is not', not 'does not
    VERB', so this is a SEPARATE, clause-scoped check reusing the existing
    complementizer clause-boundary — never the whole sentence, so an
    unrelated negation in a different clause doesn't blank an otherwise
    fine fold on this verb).

    Decline-only: this never computes negated semantics, it only withholds
    the ordinary (positive) fold's contribution."""
    units = reading.units
    for idx, unit in enumerate(units):
        lemma = unit.features.get("lemma", unit.features.get("fold", ""))
        if _crosses_clause_boundary(reading, unit, verb):
            continue
        if (
            reg.word_in_category(lemma, "negation")
            or reg.word_in_category(lemma, "negative_correlative_determiner")
            or reg.word_in_category(lemma, "negative_correlative_conjunction")
        ):
            return True
        # "no longer has 5 apples" — zero quantifier + ceased-state comparative
        # negates the following verb's continuing holding.
        if (
            idx + 1 < len(units)
            and reg.word_in_category(lemma, "zero_quantifier")
            and reg.word_in_category(_lemma(units[idx + 1]), "ceased_state_comparative")
        ):
            return True
    return False


def _is_conditional_subordinator_unit(units: list[Unit], idx: int, reg: Registry) -> bool:
    u = units[idx]
    fold = u.features.get("fold", "")
    if reg.word_in_category(_lemma(u), "conditional_subordinator"):
        return True
    if not (fold and reg.word_in_category(fold, "conditional_subordinator")):
        return False
    if u.sense() == "conjunction":
        return True
    if idx == 0 and _clause_has_subject_and_verb(units, idx + 1):
        return True
    return idx + 1 < len(units) and units[idx + 1].sense() == "complementizer"


def _clause_has_subject_and_verb(units: list[Unit], start: int) -> bool:
    saw_subject = False
    for j in range(start, len(units)):
        tail = units[j]
        if tail.surface in (".", "?", "!", ";", ","):
            break
        sense = tail.sense()
        if sense in {"name", "pronoun", "noun", "complementizer"}:
            saw_subject = True
        elif sense == "verb" and saw_subject:
            return True
    return False


def _is_unconsumed_conditional_clause(
    reading: Reading, reg: Registry
) -> ClauseQualification | None:
    """An unassumed conditional or counterfactual clause ('only if Mary pays',
    'even if Tom buys 5 apples', 'unless Tom buys 3 apples', 'as though he
    bought 5 books', 'in case Tom buys 5 books', 'as long as Tom buys 5 books',
    'in the event that ...', 'on condition that ...') returns its
    ClauseQualification so counted objects are preserved as QualifiedQuantity
    rather than unconditional factual Quantity. Elliptical default provisos
    without a subject ('unless otherwise stated') do not invalidate defaults."""
    if reading.assumption:
        return None
    units = reading.units
    for idx, u in enumerate(units):
        fold = u.features.get("fold", "")
        lemma = _lemma(u)
        # Structural counterfactual "as though" + S + V
        if (
            idx + 2 < len(units)
            and reg.word_in_category(lemma, "as_attribution_subordinator")
            and reg.word_in_category(_lemma(units[idx + 1]), "counterfactual_concessive_conjunction")
            and _clause_has_subject_and_verb(units, idx + 2)
        ):
            return ClauseQualification("counterfactual", f"{lemma} {_lemma(units[idx + 1])}")
        # Structural conditional "in case" + S + V
        if (
            idx + 2 < len(units)
            and reg.word_in_category(lemma, "conditional_case_preposition")
            and reg.word_in_category(_lemma(units[idx + 1]), "conditional_case_noun")
            and _clause_has_subject_and_verb(units, idx + 2)
        ):
            return ClauseQualification("conditional", f"{lemma} {_lemma(units[idx + 1])}")
        # Structural conditional "as/so long as" + S + V — excluded when
        # preceded by a numeric/fraction/multiplier/comparative/copula so
        # equative comparisons ("five ninths as long as it is wide",
        # "is as long as it is wide") remain untouched.
        if (
            idx + 3 < len(units)
            and (
                reg.word_in_category(lemma, "equative_marker")
                or reg.word_in_category(lemma, "so_conditional_marker")
            )
            and reg.word_in_category(_lemma(units[idx + 1]), "extent_conditional_adjective")
            and reg.word_in_category(_lemma(units[idx + 2]), "as_attribution_subordinator")
            and (
                idx == 0
                or (
                    units[idx - 1].sense() not in {"number", "fraction", "multiplier", "comparative"}
                    and not reg.word_in_category(units[idx - 1].features.get("fold", ""), "copula")
                )
            )
            and _clause_has_subject_and_verb(units, idx + 3)
        ):
            return ClauseQualification(
                "conditional",
                f"{lemma} {_lemma(units[idx + 1])} {_lemma(units[idx + 2])}",
            )
        # Structural conditional "in [the] event [that]" / "on [the] condition [that]" + S + V
        if reg.word_in_category(lemma, "conditional_frame_preposition"):
            k = idx + 1
            parts = [lemma]
            if k < len(units) and units[k].sense() == "article":
                parts.append(units[k].features.get("fold", units[k].surface.lower()))
                k += 1
            if k < len(units) and reg.word_in_category(_lemma(units[k]), "conditional_frame_noun"):
                parts.append(_lemma(units[k]))
                after_noun = k + 1
                if after_noun < len(units) and units[after_noun].sense() == "complementizer":
                    parts.append(_lemma(units[after_noun]))
                    after_noun += 1
                if after_noun < len(units) and _clause_has_subject_and_verb(units, after_noun):
                    return ClauseQualification("conditional", " ".join(parts))
        if (
            (
                u.sense() == "preposition"
                and reg.word_in_category(fold, "conditional_preposition")
            )
            or (
                idx == 0
                and u.sense() == "adjective"
                and reg.word_in_category(fold, "conditional_adjective")
            )
        ):
            saw_np = False
            for j in range(idx + 1, len(units)):
                tail = units[j]
                if tail.surface == ",":
                    if saw_np and j + 1 < len(units):
                        return ClauseQualification("conditional", fold or lemma)
                    break
                if tail.surface in (".", "?", "!", ";"):
                    break
                if (
                    tail.sense() in {"name", "pronoun", "noun", "complementizer"}
                    or "noun" in tail.senses()
                    or (
                        (entry := reg.lexicon.get(tail.features.get("fold", ""))) is not None
                        and "noun" in entry.senses
                    )
                ):
                    saw_np = True
            if not _is_conditional_subordinator_unit(units, idx, reg):
                continue
        if not _is_conditional_subordinator_unit(units, idx, reg):
            continue
        saw_subject = False
        saw_nominal = False
        for j in range(idx + 1, len(units)):
            tail = units[j]
            if tail.surface == ",":
                if idx == 0 and saw_nominal and j + 1 < len(units):
                    return ClauseQualification("conditional", fold or lemma)
                break
            if tail.surface in (".", "?", "!", ";"):
                break
            sense = tail.sense()
            if sense in {"name", "pronoun", "noun", "complementizer"}:
                saw_subject = True
                saw_nominal = True
            else:
                if sense == "verb" and saw_subject:
                    return ClauseQualification("conditional", fold or lemma)
                if (
                    "noun" in tail.senses()
                    or (
                        (entry := reg.lexicon.get(tail.features.get("fold", ""))) is not None
                        and "noun" in entry.senses
                    )
                ):
                    saw_nominal = True
    return None


def _has_exclusion_adjunct(reading: Reading, reg: Registry) -> bool:
    """An unconsumed exclusion marker ('Tom has 10 books, excluding/barring/
    excepting/saving 3 novels') makes an unqualified holding total ambiguous
    between inclusive and exclusive totals; decline rather than silently ignore
    the exclusion."""
    for u in reading.units:
        fold = u.features.get("fold", "")
        lemma = _lemma(u)
        if u.sense() == "verb" and (
            reg.word_in_category(lemma, "exclusion_scope_marker")
            or reg.word_in_category(fold, "exclusion_scope_marker")
        ):
            return True
        if u.sense() == "preposition" and (
            reg.word_in_category(lemma, "exclusion_scope_preposition")
            or reg.word_in_category(fold, "exclusion_scope_preposition")
        ):
            return True
    return False


def _has_non_episodic_adverb(
    reading: Reading, verb: Unit, reg: Registry
) -> ClauseQualification | None:
    """Habitual, epistemic, or counterfactual clause modifiers ('usually',
    'frequently', 'regularly', 'otherwise', 'likely', 'probably', ...)
    qualify a tendency, uncertainty, or alternative rather than asserting an
    exact one-time episodic count."""
    units = reading.units
    for idx, unit in enumerate(units):
        if _crosses_clause_boundary(reading, unit, verb):
            continue
        sense = unit.sense()
        lemma = _lemma(unit)
        if (
            sense == "adverb"
            and reg.word_in_category(lemma, "discontinued_state_adverb")
            and reg.word_in_category(_lemma(verb), "state")
        ):
            return ClauseQualification("discontinued", lemma)
        if sense == "adverb" and reg.word_in_category(lemma, "non_episodic_quantity_adverb"):
            return ClauseQualification("epistemic", lemma)
        if sense == "adjective" and reg.word_in_category(lemma, "non_episodic_quantity_modifier"):
            return ClauseQualification("epistemic", lemma)
        # Counterfactual discourse adverb ("Otherwise Tom has 5 apples.")
        # scopes the clause only when NOT part of an elliptical default
        # proviso ("unless otherwise stated").
        if sense == "adverb" and reg.word_in_category(lemma, "counterfactual_discourse_adverb"):
            if idx == 0 or not reg.word_in_category(_lemma(units[idx - 1]), "conditional_subordinator"):
                return ClauseQualification("counterfactual", lemma)
    return None


def _dobj_owned_by_later_qualified_verb(
    reading: Reading, verb_idx: int, dobj: Unit | None, reg: Registry
) -> bool:
    """Whether `dobj` is also the direct object of a later embedded verb in the
    same verbal chain ('Tom is known/held/found/made to have 5 apples',
    'Tom went home without buying 5 books', 'Tom is nowhere near having 5
    apples'). Prevents an earlier matrix/copula/raising verb from either
    leaking a factual Quantity or double/triple-counting the embedded verb's
    object (while preserving coordinated verbs 'bought and ate 5 apples')."""
    if dobj is None:
        return False
    units = reading.units
    try:
        dobj_idx = units.index(dobj)
    except ValueError:
        return False
    for idx2 in range(verb_idx + 1, dobj_idx):
        v2 = units[idx2]
        if v2.sense() != "verb":
            continue
        if _bound(v2, "dobj") is dobj:
            if (
                _governed_by_nonactual_infinitive(reading, idx2, reg)
                or _in_attitude_complement(reading, idx2, reg)
            ):
                return True
            # No coordinating conjunction/comma between matrix/raising verb and
            # embedded infinitive/gerund -> same shared object, owned by v2.
            if not any(
                u.sense() == "conjunction" or u.surface == ","
                for u in units[verb_idx + 1:idx2]
            ):
                return True
    return False


_MEASURE_ANAPHOR_UNRESOLVED = "$anaphor:measure-unresolved$"


def _lemma(unit: Unit) -> str:
    # an elided measure-noun anaphor ("12 yellow ONES" — mining candidate
    # measure-noun-anaphor, condense.py's merge-measure-anaphor) speaks AS
    # the antecedent document.py's `_bind_measure_anaphor` resolved it to;
    # unresolved (zero or ambiguous candidates) returns a reserved sentinel
    # no ask can ever match — this compound's OWN fold ("yellow ones") is
    # never a real measure name, so falling through to it below would be a
    # silent wrong, not a decline.
    if unit.features.get("measure_anaphor"):
        antecedent_lemma = unit.features.get("antecedent_lemma")
        return antecedent_lemma if antecedent_lemma is not None else _MEASURE_ANAPHOR_UNRESOLVED
    # a pronoun whose `refers` obligation bound cross-sentence speaks AS its
    # antecedent — the document loop's whole point
    if unit.sense() == "pronoun":
        antecedent = _bound(unit, "refers")
        if antecedent is not None:
            reference = reference_from_unit(unit)
            if reference.resolved:
                return reference.head
    return unit.features.get("lemma", unit.features.get("fold", unit.surface.lower()))


def _owner(unit: Unit) -> str | None:
    """The explicit owner of an apostrophe or determiner possessive noun.

    Ownership stays separate from the bare entity lemma. Fact admission uses
    it to preserve distinct owned entities, while owner-aware relations and
    asks use it for exact lookup.
    """
    if unit.sense() == "pronoun":
        antecedent = _bound(unit, "refers")
        if antecedent is not None:
            return antecedent.features.get("owner")
        return None
    return unit.features.get("owner")


def _qualifier(unit: Unit) -> str | None:
    """The attributive modifier of a noun merged from ADJECTIVE+NOUN or
    NOUN+NOUN (condense.py's merge-attribute / merge-compound: "coconut
    trees", "mango trees"), if any — carried on Quantity facts SEPARATELY
    from `entity` (the bare lemma stays the identity everywhere it already
    worked, e.g. "the tree ... it ..." keeps folding into one entity
    exactly as before). Only facts.py's collision handling reads this, and
    only to split a genuine same-key VALUE conflict ("coconut tree" vs
    "mango tree") into two entities — never to change identity when there
    is no conflict. A second, independent qualifier field beside `owner`
    (increment 25's mirror) — a subject can carry both when nested
    ("Tom's red car"), each read only by its own ask/collision path."""
    if unit.sense() == "pronoun":
        antecedent = _bound(unit, "refers")
        if antecedent is not None:
            return antecedent.features.get("qualifier")
        return None
    return unit.features.get("qualifier")


def _label(unit: Unit) -> str | None:
    """The trailing index label of a noun merged from NOUN + single-
    capital-letter INDEX (condense.py's merge-label: "Jar A", "Class B"),
    if any — carried on Quantity facts SEPARATELY from `entity` (the bare
    lemma stays the identity everywhere it already worked, e.g. "Jar A
    ... it ..." keeps folding into one entity exactly as before). Only
    facts.py's collision handling reads this, and only to split a genuine
    same-key VALUE conflict ("Jar A" vs "Jar B", both bare-folding to
    entity='jar') into two entities — never to change identity when
    there is no conflict. A third, independent qualifier field beside
    `owner`/`qualifier` (mining candidate labeled-entity-identity)."""
    if unit.sense() == "pronoun":
        antecedent = _bound(unit, "refers")
        if antecedent is not None:
            return antecedent.features.get("label")
        return None
    return unit.features.get("label")


def _feasible_activity_rate(verb, amount, period, reg):
    """Keep the general rate fold from reviving impossible activity durations."""
    from .reporting_periods import duration_fits

    if not (reg.word_in_category(verb, "timed_activity_verb")
            and reg.unit_in_category(amount, "duration_measure")
            and reg.unit_in_category(period, "duration_measure")):
        return True
    return duration_fits(amount.features["value"] / period.features.get("value", 1),
                         _lemma(amount), _lemma(period), reg)


def _rate_unit(reading: Reading, counted: Unit) -> Unit | None:
    """For the article rate form 'N X a/an/per U', the unit noun U."""
    units = reading.units
    try:
        i = units.index(counted)
    except ValueError:
        return None
    j = i + 1
    while j < len(units) and units[j].sense() == "punct":
        j += 1
    if j >= len(units):
        return None
    if units[j].sense() == "rate" and j + 1 < len(units) and units[j + 1].sense() == "noun":
        return units[j + 1]
    if units[j].sense() == "article":
        k = j + 1
        if k < len(units) and units[k].sense() == "noun":
            return units[k]
    return None


def simple_rate_evidence_units(reading: Reading, rate: Rate, reg: Registry) -> frozenset[int]:
    """Recover one folded rate's exact grammatical footprint.

    Reuse the ordinary subject/object bindings and rate-unit attachment;
    this is evidence about an existing fact, not a second sentence parser.
    Extra conditions or complements are deliberately outside the footprint.
    """
    candidates = []
    for verb in reading.units:
        if verb.sense() != "verb" or _lemma(verb) != rate.verb:
            continue
        subject, obj = _bound(verb, "subject"), _bound(verb, "dobj")
        if subject is None or obj is None:
            continue
        compound = rate.numerator is not None and rate.denominator is not None
        content = None
        if rate.content_ref is not None:
            content = _partitive_content_unit(reading, obj, reg)
            if content is None or reference_from_unit(content) != rate.content_ref:
                continue
        unit = (_compound_rate_span(reading, obj, reg) if compound
                else _rate_unit(reading, content or obj))
        if (unit is None or _lemma(subject) != rate.entity or _lemma(obj) != rate.measure
                or _lemma(unit) != rate.per
                or obj.features.get("value") != (rate.numerator if compound else rate.value)
                or (compound and unit.features.get("value") != rate.denominator)):
            continue
        ids = {verb.uid, subject.uid, obj.uid, unit.uid}
        if content is not None:
            ids.add(content.uid)
            ids.update(u.uid for u in reading.units if reg.unit_in_category(u, "partitive")
                       and _bound(u, "anchor") is obj and _bound(u, "object") is content)
        ids.update(u.uid for u in reading.units
                   if obj.span[1] < u.span[0] < unit.span[0] and (
                       u.sense() == "rate" or (compound and u.sense() == "preposition"
                                              and reg.word_in_category(_lemma(u), "span_preposition"))))
        candidates.append(frozenset(ids))
    return candidates[0] if len(candidates) == 1 else frozenset()


def price_quote_evidence(reading: Reading, price: Price, reg: Registry):
    """The currency and exact footprint of one independently stated unit price.

    A previous purchase's total is not a reusable offer. Require a price
    predicate with its own bound item and currency, and retain any unread
    complement for the caller's completeness check.
    """
    candidates = []
    for verb in reading.units:
        if verb.sense() != "verb" or not reg.word_in_category(_lemma(verb), "price_verb"):
            continue
        subject, obj = _bound(verb, "subject"), _bound(verb, "dobj")
        if (subject is None or obj is None or _lemma(subject) != price.item
                or obj.features.get("value") != price.value
                or not reg.word_in_category(_lemma(obj), "currency_measure")
                or subject.features.get("value_kind")):
            continue
        ids = {verb.uid, subject.uid, obj.uid}
        after = reading.units.index(obj) + 1
        if after < len(reading.units) and (
            reading.units[after].sense() == "quantifier"
            or reg.unit_in_category(reading.units[after], "postnominal_distributive_adverb")
        ):
            ids.add(reading.units[after].uid)
        candidates.append((_lemma(obj), frozenset(ids)))
    return candidates[0] if len(candidates) == 1 else None


def _compound_rate_span(reading: Reading, counted: Unit, reg: Registry) -> Unit | None:
    """'reads 8 pages in 20 minutes' — a COMPOUND rate stated as two
    numbers (an amount and an elapsed span) rather than the simple 'N ITEM
    a/an/per U' article form `_rate_unit` recognizes. Scans forward from
    the counted item, within the same clause, for a preposition in the
    pack-declared `span_preposition` category (structure, not a literal
    string — the 'per'->'rate' sense is the precedent: a word-specific
    fact belongs in the pack, never compared against in Python) that
    itself introduces a counted noun (the span); an intervening
    prepositional frame outside that category ("of a book") is simply not
    a match and the scan continues past it — a LATER, unrelated member
    (e.g. a location, "in the library") that fails the counted-noun test
    still returns None rather than searching further, the same definitive-
    or-decline caution as the rest of this module. A verb or clause
    boundary reached first means no compound span is stated here at all."""
    units = reading.units
    try:
        i = units.index(counted)
    except ValueError:
        return None
    for idx in range(i + 1, len(units)):
        unit = units[idx]
        if unit.sense() == "complementizer" or unit.surface in (".", "?", "!"):
            return None
        if unit.sense() == "verb":
            return None  # a second clause starts here
        if unit.sense() == "preposition" and reg.word_in_category(
            _lemma(unit), "span_preposition"
        ):
            j = idx + 1
            while j < len(units) and units[j].sense() == "article":
                j += 1
            if (
                j < len(units)
                and units[j].sense() == "noun"
                and units[j].features.get("value_kind") == "count"
            ):
                return units[j]
            return None
    return None


def _price_each_value(
    reading: Reading, counted: Unit, reg: Registry, stop_at_list_boundary: bool = False
) -> float | None:
    """'N ITEM at/for $PRICE each' — the PER-UNIT price, when a
    currency-valued noun sits between the counted item and a trailing
    'each' quantifier. Returns None for the plain distributive form ('2
    notebooks for EACH of his children'), which stays a silent skip.

    stop_at_list_boundary additionally stops at a comma: in a purchase
    list ("A, B at $X each") an unpriced FIRST item must not borrow a
    LATER item's price. Off by default — a bare comma is not a clause
    boundary for every verb's rate-marker scan (widening it broke an
    unrelated 'contains 8 bags ..., and ... each bag' holding elsewhere;
    ask only the purchase-conjunction caller opts in)."""
    units = reading.units
    try:
        i = units.index(counted)
    except ValueError:
        return None
    price: Unit | None = None
    allow_next_price_verb = False
    for idx in range(i + 1, len(units)):
        unit = units[idx]
        if unit.surface in (".", "?", "!"):
            break
        if unit.sense() in ("complementizer", "wh_which"):
            if (idx + 1 < len(units)
                    and units[idx + 1].sense() == "verb"
                    and reg.unit_in_category(units[idx + 1], "price_verb")):
                allow_next_price_verb = True
                continue
            break
        if unit.sense() == "verb":
            if allow_next_price_verb and reg.unit_in_category(unit, "price_verb"):
                allow_next_price_verb = False
                continue
            break
        allow_next_price_verb = False
        if stop_at_list_boundary and unit.surface in (",", ";"):
            break
        if unit.sense() == "quantifier" or reg.unit_in_category(unit, "postnominal_distributive_adverb"):
            return float(price.features["value"]) if price is not None else None
        if (
            price is None
            and unit.sense() == "noun"
            and unit.features.get("value_kind") == "count"
            and reg.unit_in_category(unit, "currency")
        ):
            price = unit
    return None


def _nonadditive_item_list(reading: Reading, item: Unit, reg: Registry) -> bool:
    """Two alternative counted objects do not assert either count as an event."""
    tail = reading.units[reading.units.index(item) + 1:]
    return any(u.sense() == "conjunction" and not reg.word_in_category(_lemma(u), "holder_list_conjunction")
               for u in tail) and all(
        u.sense() in ("article", "conjunction", "punct")
        or (u.sense() == "noun" and u.features.get("value_kind") == "count")
        for u in tail
    )


def _conjoined_purchase_items(
    reading: Reading, reg: Registry, first_item: Unit, *, allow_relative_price: bool = False
) -> list[tuple[Unit, float, float | None]]:
    """Additional purchased items conjoined to `first_item` in a list like
    'A at $X each, B, and C at $Z each' — the verb's dobj obligation only
    binds the FIRST item (a general, pre-existing limitation); this walks
    the tail, segmenting on top-level commas/conjunctions, and returns
    (item, quantity, price-or-None) for every SIBLING found (first_item
    excluded). A segment's price counts only when that segment has its
    OWN 'each' — a flat-priced COUNTED item with no 'each' and a
    quantity other than exactly 1 returns (item, qty, None), same as an
    unpriced one, so the caller's all-or-decline total stays honest (a
    flat 'for $N' on a qty > 1 item is genuinely ambiguous — total or
    each? — and stays unbuilt). A SINGULAR item — quantity exactly 1,
    whether spelled with an explicit '1' or an indefinite article that
    merged no count at all ("1 computer game for $90" / "a hat for
    $10") — has no such ambiguity: 'for $N' can only mean the one unit's
    own price, so it returns (item, 1.0, price) whenever a currency noun
    is present with no distributive 'each' — the flat-priced-singleton
    class, same mechanism as the top-level dobj case in `learn()`."""
    units = reading.units
    try:
        i = units.index(first_item)
    except ValueError:
        return []
    conjuncts: list[tuple[Unit, float, float | None]] = []
    segment: list[Unit] = []
    # the FIRST segment (up to the first delimiter) is first_item's OWN
    # trailing clause ("at $10 each") — already handled by the caller, not
    # a new conjunct. Only segments after the first delimiter count.
    seen_delimiter = False

    def _flush(seg: list[Unit]) -> None:
        has_each = any(
            u.sense() == "quantifier" or reg.unit_in_category(u, "postnominal_distributive_adverb")
            for u in seg
        )
        item = next(
            (
                u for u in seg
                if u.sense() == "noun"
                and u.features.get("value_kind") == "count"
                and not reg.unit_in_category(u, "currency")
            ),
            None,
        )
        if item is not None:
            qty = float(item.features["value"])
            price: Unit | None = None
            if has_each:
                for u in seg:
                    if (
                        u is not item
                        and u.sense() == "noun"
                        and u.features.get("value_kind") == "count"
                        and reg.unit_in_category(u, "currency")
                    ):
                        price = u
            elif qty == 1.0:
                # a SINGULAR counted item ("1 computer game for $90") with
                # no 'each' — flat total is unambiguous at quantity 1.
                price = next(
                    (
                        u for u in seg
                        if u is not item
                        and u.sense() == "noun"
                        and u.features.get("value_kind") == "count"
                        and reg.unit_in_category(u, "currency")
                    ),
                    None,
                )
            conjuncts.append((
                item,
                qty,
                float(price.features["value"]) if price is not None else None,
            ))
            return
        if has_each:
            return  # a per-unit shape with no explicit count is unbuilt — skip
        # no explicitly-counted item: a bare singular noun ("a hat") plus
        # a flat currency price with no 'each' is a single flat-priced
        # unit — quantity 1, price the flat total.
        bare_item = next(
            (
                u for u in seg
                if u.sense() == "noun"
                and u.features.get("value_kind") != "count"
                and not reg.unit_in_category(u, "currency")
            ),
            None,
        )
        if bare_item is None:
            return
        price = next(
            (
                u for u in seg
                if u.sense() == "noun"
                and u.features.get("value_kind") == "count"
                and reg.unit_in_category(u, "currency")
            ),
            None,
        )
        if price is None:
            return
        conjuncts.append((bare_item, 1.0, float(price.features["value"])))

    allow_next_price_verb = False
    for idx in range(i + 1, len(units)):
        unit = units[idx]
        if unit.surface in (".", "?", "!"):
            break
        if unit.sense() == "complementizer":
            if (allow_relative_price and idx + 1 < len(units)
                    and units[idx + 1].sense() == "verb"
                    and reg.unit_in_category(units[idx + 1], "price_verb")):
                allow_next_price_verb = True
                continue
            break
        if unit.sense() == "verb":
            if allow_next_price_verb and reg.unit_in_category(unit, "price_verb"):
                allow_next_price_verb = False
                continue
            # a second finite clause starts here (its own subject/verb, not
            # a sibling noun phrase in first_item's list) — stop WITHOUT
            # flushing the in-progress segment. Purchase-item lists almost
            # never coordinate a whole second clause before the period, but
            # state-verb sentences commonly do ("Sam has 3 apples, and
            # Kendall has 6 dimes"); walking into the second clause would
            # read ITS subject/dobj as a sibling of first_item, and
            # flushing an in-progress segment here would misattribute that
            # clause's own subject noun phrase ("...and her 6 dimes are on
            # the table") to first_item's entity instead of declining.
            segment = []
            break
        allow_next_price_verb = False
        if unit.surface in (",", ";") or unit.sense() == "conjunction":
            if seen_delimiter and segment:
                _flush(segment)
            segment = []
            seen_delimiter = True
            continue
        if not seen_delimiter:
            continue  # still inside first_item's own trailing clause
        segment.append(unit)
    if segment:
        _flush(segment)
    return conjuncts


def _conjoined_bare_number_events(
    reading: Reading,
    reg: Registry,
    first_item: Unit,
    *,
    allow_additive_comparative: bool = False,
) -> list[float]:
    """'Vera ... sold 5 last week and 7 this week' — a further sibling of
    `_conjoined_purchase_items` for an EVENT verb whose sibling conjunct
    states no item noun of its own AT ALL: a bare, unmerged count VALUE
    (never condensed into a counted noun, unlike `first_item` itself),
    optionally trailing a bare temporal modifier ('this week', 'last
    month' — the `timeperiod` category, structure only, never a literal).
    Such a conjunct names no item because none IS stated — the only
    coherent reading is that it counts ANOTHER occurrence of the SAME item
    the verb's bound dobj (`first_item`) already counts, so the walker
    hands back its bare value for the caller to fold as another event
    Quantity under the head's own entity/measure/verb — inheriting, never
    inventing, a measure.

    Structural gate, no lexicon: a segment matches only when it holds
    EXACTLY one count-value unit whose own sense is 'value' (a genuinely
    NAMED item, however sparse-looking, is `_conjoined_purchase_items`'s
    job, not this one — this walker never fires where that one already
    would) and every noun-sense unit in the segment is a `timeperiod`
    category member (a bare temporal adjunct never disqualifies the
    conjunct; ANY other noun means a real item WAS stated and this walker
    declines that segment entirely, leaving it to the noun-bearing path).
    Zero or multiple bare values in a segment is an ambiguous shape and
    silently declines, same discipline as `_conjoined_purchase_items`.

    A caller that has already proved the governing verb carries event polarity
    may additionally admit exactly one positive `more_dir` comparative. In a
    coordinated event tail, ``N more`` states another N occurrences; an
    untagged verb cannot sign that contribution and leaves it to ordinary
    value-accounting instead.
    """
    units = reading.units
    try:
        i = units.index(first_item)
    except ValueError:
        return []
    values: list[float] = []
    segment: list[Unit] = []
    seen_delimiter = False

    def _flush(seg: list[Unit]) -> None:
        bare_values = [
            u
            for u in seg
            if u.sense() == "value" and u.features.get("value_kind") == "count"
        ]
        if len(bare_values) != 1:
            return
        comparatives = [u for u in seg if u.sense() == "comparative"]
        additive_comparative = (
            allow_additive_comparative
            and len(comparatives) == 1
            and reg.word_in_category(_lemma(comparatives[0]), "more_dir")
            and not any(
                reg.word_in_category(_lemma(u), "relational_marker")
                for u in seg
            )
        )
        # Only temporal adjunct furniture may accompany the bare count. A
        # comparative/multiplier/adjective otherwise changes its semantics
        # and remains available to value-accounting. Relative attributes such
        # as ``last`` have already condensed with their period noun;
        # demonstrative period phrases may retain an article, and
        # prepositional period phrases retain the prep.
        allowed_senses = {"value", "noun", "article", "preposition"}
        if additive_comparative:
            allowed_senses.add("comparative")
        if any(u.sense() not in allowed_senses for u in seg):
            return
        other_nouns = [
            u
            for u in seg
            if u.sense() == "noun"
            and not reg.word_in_category(
                u.features.get("lemma", u.features.get("fold", "")), "timeperiod"
            )
        ]
        if other_nouns:
            return  # a real item WAS stated here — not this walker's class
        values.append(float(bare_values[0].features["value"]))

    for unit in units[i + 1 :]:
        if unit.sense() == "complementizer" or unit.surface in (".", "?", "!"):
            break
        if unit.sense() == "verb":
            # a second finite clause starts here — same caution as
            # `_conjoined_purchase_items`: never misattribute its subject.
            segment = []
            break
        if unit.surface == "," or unit.sense() == "conjunction":
            if seen_delimiter and segment:
                _flush(segment)
            segment = []
            seen_delimiter = True
            continue
        if not seen_delimiter:
            continue  # still inside first_item's own trailing clause
        segment.append(unit)
    if segment:
        _flush(segment)
    return values


def _has_event_polarity(verb_lemma: str, reg: Registry) -> bool:
    """True when `verb_lemma` carries a polarity-tagged category (acquire/
    lose and their subcategories: purchase, produce, receive, sell, ...) —
    the SAME strict-mode test answer.py's `_sign(strict=True)` applies
    downstream to decide whether an event Quantity can ever be signed.
    Mirrored here rather than imported (answer.py is the consumer layer,
    learn.py the fold) so the conjunct walker's gate can ask the identical
    question the fold will ask later: an UNTAGGED verb ('want', 'need' —
    deliberately unsignable per packs/core-english/categories/core.yaml)
    must keep declining exactly as it already does. Recovering conjunct
    siblings for a verb the fold can never sign would manufacture Quantity
    facts that only ever sit inert — harmless by construction, but exactly
    the kind of scope creep the polarity invariant exists to forbid, so the
    gate withholds them at the source instead."""
    for tag in reg.word_categories.get(verb_lemma, ()):
        if reg.root_sense(tag) != "verb":
            continue
        for cat in reg.cat_ancestors(tag):
            if cat in reg.category_polarity:
                return True
    return False


def _is_rate(
    reading: Reading,
    counted: Unit,
    stop_at_list_boundary: bool = False,
    reg: Registry | None = None,
) -> bool:
    """'$10 an hour' / '20 hours a month' / '$2 per pound' / '2 boxes at a time' — a counted noun
    followed by a rate marker (the `rate` sense), by article+noun, or by
    `at + indefinite_article + batch_iteration_unit` ('at a time') is a
    PER-UNIT / PER-STEP RATE, not a holding or total count. Skip the flat
    quantity fold and let value accounting decline.

    stop_at_list_boundary additionally stops the DISTRIBUTIVE scan at a
    bare comma or conjunction: in a purchase list ("a hat for $10 and 3
    shirts at $5 each") the second item's trailing 'each' must never leak
    backward and misclassify the FIRST, flat-priced item as a rate. The object event scan
    opts in for both purchases and transfers."""
    units = reading.units
    try:
        i = units.index(counted)
    except ValueError:
        return False
    j = i + 1
    while j < len(units) and units[j].sense() == "punct":
        j += 1
    if j >= len(units):
        return False
    if units[j].sense() == "rate":
        return True
    if units[j].sense() == "article":
        k = j + 1
        if k < len(units) and units[k].sense() == "noun":
            return True
    if (
        reg is not None
        and units[j].sense() == "preposition"
        and reg.word_in_category(_lemma(units[j]), "at_bound_preposition")
        and j + 2 < len(units)
        and units[j + 1].sense() == "article"
        and reg.word_in_category(_lemma(units[j + 1]), "indefinite_article")
        and units[j + 2].sense() == "noun"
        and reg.word_in_category(_lemma(units[j + 2]), "batch_iteration_unit")
    ):
        return True
    # DISTRIBUTIVE: "2 notebooks for EACH of his children" — a quantifier
    # after the counted noun (within this clause) makes the count
    # per-recipient, i.e. a rate. Scan right until a clause boundary.
    for unit in units[j:]:
        if unit.sense() in ("complementizer",) or unit.surface in (".", "?", "!"):
            break
        if stop_at_list_boundary and (
            unit.surface == "," or unit.sense() == "conjunction"
        ):
            break
        if unit.sense() == "quantifier" or (
            reg is not None and reg.unit_in_category(unit, "postnominal_distributive_adverb")
        ):
            return True
    return False


def _distributive_event_recipient_count(
    reading: Reading, counted: Unit, reg: Registry
) -> float | None:
    """A single counted recipient group must be governed by the transfer.

    The distributive can follow the item or introduce a partitive group.
    Additional recipient groups need their own account. Never multiply the
    first group alone or search later clauses for a convenient count.
    """
    tail = reading.units[reading.units.index(counted) + 1:]
    if len(tail) < 3:
        return None

    def in_category(unit, category):
        return reg.word_in_category(_lemma(unit), category)

    if (in_category(tail[0], "postpositive_distributive_quantifier")
            and in_category(tail[1], "recipient_receipt_preposition")):
        group = tail[2:]
    elif (in_category(tail[0], "recipient_receipt_preposition")
          and in_category(tail[1], "partitive_distributive_quantifier")
          and in_category(tail[2], "partitive")):
        group = tail[3:]
    else:
        return None
    if group and group[0].sense() == "article":
        group = group[1:]
    if not group or any(unit.sense() != "punct" for unit in group[1:]):
        return None
    recipient = group[0]
    if (recipient.sense() != "noun" or recipient.features.get("value_kind") != "count"
            or not in_category(recipient, "allocation_recipient")):
        return None
    return recipient.features["value"]


def _flat_purchase_price(reading: Reading, item: Unit, reg: Registry) -> float | None:
    """'a hat for $10' — a FLAT TOTAL price for a purchased item that
    carries no explicit count (a bare singular noun, quantity 1 by the
    article's own reading), stated via a preposition anchored to the item
    itself. Anchoring on the preposition's resolved 'anchor' obligation
    (structural binding, not position) is what keeps a beneficiary/
    duration/exchange 'for' ("bought it for his brother", "worked for 3
    hours") from misfiring: those anchor to something else, or their
    object isn't a currency noun — either way this returns None and the
    item declines exactly as it did before this fact existed. A
    'each' immediately trailing the price is the PER-UNIT shape
    (_price_each_value/_is_rate's job already) and is left alone here to
    avoid double-counting."""
    for prep in reading.units:
        if prep.sense() != "preposition":
            continue
        if _bound(prep, "anchor") is not item:
            continue
        obj = _bound(prep, "object")
        if (
            obj is None
            or obj.sense() != "noun"
            or obj.features.get("value_kind") != "count"
            or not reg.unit_in_category(obj, "currency")
        ):
            continue
        units = reading.units
        try:
            k = units.index(obj) + 1
        except ValueError:
            k = len(units)
        while k < len(units) and units[k].sense() == "punct":
            k += 1
        if k < len(units) and (
            units[k].sense() == "quantifier"
            or reg.unit_in_category(units[k], "postnominal_distributive_adverb")
        ):
            continue  # "$10 each/apiece" anchored here — a per-unit price, not flat
        return float(obj.features["value"])
    # Also handle an immediate relative price clause on a singleton item:
    # "one hydrangea that cost $12.50" (without trailing distributive 'each').
    units = reading.units
    try:
        idx = units.index(item)
    except ValueError:
        return None
    if (
        idx + 3 < len(units)
        and units[idx + 1].sense() == "complementizer"
        and units[idx + 2].sense() == "verb"
        and reg.unit_in_category(units[idx + 2], "price_verb")
        and units[idx + 3].sense() == "noun"
        and units[idx + 3].features.get("value_kind") == "count"
        and reg.unit_in_category(units[idx + 3], "currency")
    ):
        k = idx + 4
        while k < len(units) and units[k].sense() == "punct":
            k += 1
        if k < len(units) and (
            units[k].sense() == "quantifier"
            or reg.unit_in_category(units[k], "postnominal_distributive_adverb")
        ):
            return None
        return float(units[idx + 3].features["value"])
    return None


def _sentence_time(reading: Reading, reg: Registry) -> str | None:
    """One exact calendar-point adjunct scopes every fact the sentence yields.

    Sentence-initial timeperiods retain their historical broad behavior. A
    trailing adjunct is narrower: one postverbal PP must be licensed by the
    adposition-role registry as exactly ``temporal-point``. Other temporal
    roles and competing point labels remain unstamped.

    NORMALISATION — a leading PREPOSITION is stripped; anything else is kept.

    A preposition MARKS the adjunct; it does not name a different time. So "on
    Monday", "by Monday" and a bare "Monday" are the SAME moment, and used to be
    three different labels — and because `time` is part of `Quantity.key()`, three
    different FACT IDENTITIES. That is a latent bug: two facts about one Monday
    could neither dedupe nor be recognised as same-time.

    A DETERMINER is not noise and is NOT stripped: "last year" and "this year" are
    genuinely different moments that share the timeperiod noun `year`. Collapsing
    them (e.g. by keying on the lemma) would make the mixed-time refusals stop
    firing and turn a decline into a WRONG. The distinction is structural — a
    sense, not a word list.

    This is still an opaque LABEL, comparable only for equality. Relative
    `EventTime` coordinates and their `Before` facts are a separate channel;
    they never order this calendar surface (docs/deixis.md §1.3). Equality is
    all the temporal origo needs to REFUSE the wrong month, which is the
    precision half of the month fix.
    """
    for unit in reading.units:
        sense = unit.sense()
        if sense == "verb":
            break  # no leading adjunct; try the narrower postverbal shape
        if (
            sense == "noun"
            and "value" not in unit.features
            and reg.word_in_category(
                unit.features.get("lemma", unit.features.get("fold", "")), "timeperiod"
            )
        ):
            idx = reading.units.index(unit)
            fold = unit.features.get("fold", "")
            prev = reading.units[idx - 1] if idx > 0 else None
            if prev is not None and prev.sense() in ("punct", "preposition"):
                prev = None
            if prev is None:
                return fold
            return f"{prev.features.get('fold', '')} {fold}"

    # A bare qualified relative period may trail its predicate without a
    # preposition (``bought cars last month``).  Condensation preserves this
    # as its own noun unit rather than letting it become the head of the
    # preceding object.  Exactly one same-clause period supplies the sentence
    # label; competing periods remain unstamped rather than guessed.
    first_verb = next(
        (unit for unit in reading.units if unit.sense() == "verb"), None
    )
    if first_verb is not None:
        relative_periods = []
        for unit in reading.units:
            if unit.span[0] <= first_verb.span[1] or unit.sense() != "noun":
                continue
            qualifier = unit.features.get("qualifier")
            head = unit.features.get("lemma", unit.features.get("fold", ""))
            if (
                isinstance(qualifier, str)
                and reg.word_in_category(qualifier, "relative_period_attribute")
                and (
                    reg.word_in_category(head, "duration_measure")
                    or reg.word_in_category(head, "timeperiod")
                )
                and not _crosses_clause_boundary(reading, unit, first_verb)
            ):
                relative_periods.append(unit.features.get("fold", head))
        if len(relative_periods) == 1:
            return relative_periods[0]

    point_objects: list[tuple[Unit, Unit]] = []
    governed: list[tuple[Unit, str]] = []
    for prep in reading.units:
        if prep.sense() != "preposition":
            continue
        obj = _bound(prep, "object")
        if (
            obj is None
            or obj.sense() != "noun"
            or "value" in obj.features
            or not reg.word_in_category(_lemma(obj), "timeperiod")
        ):
            continue
        point_objects.append((prep, obj))
        verb = _temporal_governing_verb(reading, prep)
        if verb is None or prep.span[0] <= verb.span[1]:
            continue
        roles = _matching_adposition_roles(_lemma(prep), obj, verb, reg)
        if roles != ["temporal-point"]:
            continue
        governed.append((verb, obj.features.get("fold", _lemma(obj))))

    verbs = {verb.uid: verb for verb, _label in governed}
    if len(verbs) != 1:
        return None
    verb = next(iter(verbs.values()))
    labels: set[str] = set()
    for prep, obj in point_objects:
        if prep.span[0] <= verb.span[1] or _crosses_clause_boundary(
            reading, prep, verb
        ):
            continue
        if _matching_adposition_roles(_lemma(prep), obj, verb, reg) == [
            "temporal-point"
        ]:
            labels.add(obj.features.get("fold", _lemma(obj)))
    return next(iter(labels)) if len(labels) == 1 else None


def _conjunct_anchors(reading: Reading, reg: Registry, facts: list[Fact]) -> list[Fact]:
    """Project adjuncts of parallel counted objects onto their own occurrences.

    Require an existing, complete segmentation. Every conjunct must bind
    the same kinds of adjunct. A trailing modifier alone cannot decide
    between a shared frame and a restriction of only the last object.
    """
    quantities = [f for f in facts if isinstance(f, Quantity) and f.event_position]
    if not any(q.segment is not None for q in quantities):
        return []
    units = reading.units
    verbs = [u for u in units if u.sense() == "verb"]
    if len(verbs) != 1:
        return []
    verb = verbs[0]
    pos = reading.sentence_index, verb.span[0]
    if (_nonfuture_modal_in_clause(reading, verb, reg) or _clause_negated(reading, verb, reg)
            or any(q.event_position != pos or q.is_state for q in quantities)):
        return []
    objects = [i for i, u in enumerate(units) if u.sense() == "noun" and "value" in u.features]
    if len(objects) != len(quantities) or _bound(verb, "dobj") is not units[objects[0]]:
        return []
    predicate = event_id(reading.sentence_index, verb.uid)
    anchors = []
    expected = None
    for index, (i, q) in enumerate(zip(objects, quantities)):
        obj = units[i]
        if ((q.segment or 0) != index or q.measure != _lemma(obj)
                or q.value != obj.features["value"]):
            return []
        end = objects[index + 1] if index + 1 < len(objects) else len(units)
        tail = units[i + 1:end]
        if index + 1 < len(objects):
            if not tail or not reg.word_in_category(_lemma(tail[-1]), "holder_list_conjunction"):
                return []
            tail = tail[:-1]
        event = conjunct_id(predicate, index)
        frame = set()
        for u in tail:
            key = _lemma(u)
            if u.sense() in {"punct", "article"}:
                continue
            if u.sense() == "time" and reg.word_in_category(key, "day_deictic_marker"):
                if key not in reg.temporal_offsets or "time" in frame:
                    return []
                anchors.append(EventTime(provenance=q.provenance, event=event, entity=q.entity,
                                         verb=q.verb, obj=q.measure, marker=key,
                                         offset=float(reg.temporal_offsets[key])))
                frame.add("time")
            elif u.sense() == "preposition" and _bound(u, "anchor") is obj:
                site = _bound(u, "object")
                if (site not in tail or "place" in frame or _owner(site) or _qualifier(site)
                        or not reg.word_in_category(key, "quantity_site_preposition")
                        or not reg.word_in_category(_lemma(site), "purchase_context_site")):
                    return []
                roles = _matching_adposition_roles(key, site, verb, reg)
                referential, indefinite = _referential_adposition_object(reading, u, site, reg)
                if "spatial-location" not in roles or not referential or indefinite:
                    return []
                anchors.append(VerbalRelation(provenance=q.provenance, event=event, entity=q.entity,
                                             verb=q.verb, prep=key, obj=_lemma(site),
                                             role="spatial-location"))
                frame.add("place")
            elif not any(p.sense() == "preposition" and _bound(p, "object") is u for p in tail):
                return []
        if not frame or expected is not None and expected != frame:
            return []
        expected = frame
    return anchors


def _deictic_event_times(
    reading: Reading, reg: Registry, provenance: Provenance
) -> list[EventTime]:
    """Anchor one unambiguous predicate to one declared relative moment.

    Marker membership and signed coordinates are pack data.  This fold only
    performs structural attachment: one marker, one same-clause verb, and a
    bound subject.  Coordinated predicates or competing markers stay
    uncommitted until the reader can prove their individual scopes.
    """

    markers = [
        unit
        for unit in reading.units
        if unit.sense() == "time"
        and reg.word_in_category(_lemma(unit), "deictic_temporal_marker")
        and _lemma(unit) in reg.temporal_offsets
    ]
    if len(markers) != 1:
        return []
    marker = markers[0]
    verbs = [
        unit
        for unit in reading.units
        if unit.sense() == "verb"
        and not _crosses_clause_boundary(reading, marker, unit)
    ]
    if len(verbs) != 1:
        return []
    verb = verbs[0]
    if _nonfuture_modal_in_clause(reading, verb, reg):
        return []
    subject = _bound(verb, "subject")
    if subject is None or subject.sense() not in ("name", "pronoun", "noun"):
        return []
    if subject.sense() == "pronoun" and _bound(subject, "refers") is None:
        return []
    dobj = _bound(verb, "dobj")
    return [
        EventTime(
            provenance=provenance,
            event=event_id(reading.sentence_index, verb.uid),
            entity=_lemma(subject),
            verb=_lemma(verb),
            obj=_lemma(dobj) if dobj is not None else None,
            marker=_lemma(marker),
            offset=float(reg.temporal_offsets[_lemma(marker)]),
        )
    ]


def _matching_adposition_roles(
    marker: str, obj: Unit, verb: Unit, reg: Registry
) -> list[str]:
    """Return every declarative role licensed by this exact PP frame."""

    if obj.sense() not in {"noun", "name"}:
        return []
    roles = reg.matching_adposition_roles(
        marker, _lemma(obj), verb.features.get("fold", ""),
        name_object=obj.sense() == "name")
    # Recurrent weekdays cannot locate an event at a single calendar point.
    if obj.features.get("number") == "plural" and reg.word_in_category(_lemma(obj), "named_weekday"):
        return [role for role in roles if role != "temporal-point"]
    return list(roles)



def _referential_adposition_object(
    reading: Reading, prep: Unit, obj: Unit, reg: Registry
) -> tuple[bool, bool]:
    """Whether an object is referential, plus whether it is indefinite."""

    if obj.sense() == "name":
        return True, False
    if obj.sense() != "noun":
        return False, False
    units = reading.units
    between = units[units.index(prep) + 1 : units.index(obj)]
    articles = [unit for unit in between if unit.sense() == "article"]
    referential = bool(
        articles
        or _owner(obj) is not None
        or reg.word_in_category(_lemma(obj), "bare_pp_object")
    )
    indefinite = any(
        reg.word_in_category(_lemma(article), "indefinite_article")
        for article in articles
    )
    return referential, indefinite


def _has_placement_complement(
    reading: Reading, verb: Unit, item: Unit, reg: Registry
) -> bool:
    """Require a local destination without assigning a place to a deictic adverb."""
    from .patterns import is_referential_entity

    tail = reading.units[reading.units.index(item) + 1:]
    if tail and reg.word_in_category(_lemma(tail[0]), "event_place_anaphor"):
        return True
    for prep in tail:
        if prep.sense() != "preposition":
            continue
        anchor = _bound(prep, "anchor")
        if anchor is not item and anchor is not verb:
            continue
        marker = _lemma(prep)
        if not (reg.word_in_category(marker, "spatial_location_preposition")
                or reg.word_in_category(marker, "spatial_goal_preposition")):
            continue
        place = _bound(prep, "object")
        if place is None or not is_referential_entity(
            reading, place, reg, bare_reference_category="bare_pp_object"
        ):
            continue
        if (place.sense() == "name"
                or reg.word_in_category(_lemma(place), "quantity_location")
                or reg.word_in_category(_lemma(place), "spatial_reference_noun")
                or reg.word_in_category(_lemma(place), "quantity_container")):
            return True
    return False


def _spatial_verbal_relations(
    reading: Reading, reg: Registry, provenance: Provenance
) -> list[VerbalRelation]:
    """Preserve a spatial PP whose role boundary is fully declared.

    Preposition attachment already supplies the grammatical structure: the
    marker binds left to its governing verb and right to its object.  This fold
    adds semantic licences only where pack data also proves (a) a spatial
    marker, (b) a spatial common-noun reference or an explicit name, and (c) a
    compatible copular or motion frame.  It records the exact marker rather
    than collapsing ``in``/``into``/``from``/``to`` into one location label.

    The relation is supplementary evidence and consumes no units.  Existing
    fragment guards therefore continue to decline an otherwise unread
    sentence; this fact cannot turn a partial arithmetic reading into an
    answer merely by making its PP inspectable.
    """

    relations: list[VerbalRelation] = []
    units = reading.units
    for prep in units:
        if prep.sense() != "preposition":
            continue
        marker = _lemma(prep)
        if not reg.word_in_category(marker, "spatial_preposition"):
            continue
        anchor = _bound(prep, "anchor")
        obj = _bound(prep, "object")
        if anchor is None or anchor.sense() != "verb" or obj is None:
            continue
        # A matched class restriction cannot also locate a named subject.
        # Exclude it before deriving either a relation or a location event.
        if obj.features.get("class_location"):
            continue
        if _nonfuture_modal_in_clause(reading, anchor, reg):
            continue

        subject = _bound(anchor, "subject")
        if subject is None or subject.sense() not in ("name", "pronoun"):
            continue
        if subject.sense() == "pronoun" and _bound(subject, "refers") is None:
            continue

        roles = [
            role
            for role in _matching_adposition_roles(marker, obj, anchor, reg)
            if role.startswith("spatial-")
        ]
        if len(roles) != 1:
            continue
        referential, indefinite = _referential_adposition_object(
            reading, prep, obj, reg
        )
        if not referential:
            continue

        relations.append(
            VerbalRelation(
                provenance=provenance,
                entity=_lemma(subject),
                verb=_lemma(anchor),
                prep=marker,
                obj=_lemma(obj),
                role=roles[0],
                polarity=not _negated(reading, anchor),
                indef_obj=indefinite,
                event=event_id(reading.sentence_index, anchor.uid),
            )
        )
    return relations


def _clause_modals(reading: Reading, verb: Unit):
    return (unit for unit in reading.units
            if unit.sense() == "modal" and not _crosses_clause_boundary(reading, unit, verb))


def _nonfuture_modal_in_clause(
    reading: Reading, verb: Unit, reg: Registry
) -> bool:
    """Whether a capacity/hypothetical modal scopes this predicate.

    A future modal still locates an asserted event on the narrative axis;
    capacity, permission, and obligation modals do not assert that the event
    occurs.  The split is entirely pack-declared through ``future_modal``.
    """

    return any(not reg.word_in_category(_lemma(unit), "future_modal")
               for unit in _clause_modals(reading, verb))


def _location_events_from_spatial(
    relations: list[VerbalRelation], reg: Registry
) -> list[LocationEvent]:
    """Project declared spatial frames onto event-local location fluents."""

    out: list[LocationEvent] = []
    for relation in relations:
        if relation.event is None:
            continue
        effect = None
        if (
            relation.polarity
            and relation.role == "spatial-goal"
            and reg.word_in_category(
                relation.verb, "location_initiating_verb"
            )
        ):
            effect = "initiates"
        elif (
            relation.polarity
            and relation.role == "spatial-source"
            and reg.word_in_category(
                relation.verb, "location_terminating_verb"
            )
        ):
            effect = "terminates"
        elif relation.role == "spatial-location" and reg.word_in_category(
            relation.verb, "location_state_verb"
        ):
            effect = "holds" if relation.polarity else "not-holds"
        if effect is None:
            continue
        out.append(
            LocationEvent(
                provenance=replace(
                    relation.provenance, source="inference/location-frame"
                ),
                event=relation.event,
                entity=relation.entity,
                place=relation.obj,
                effect=effect,
            )
        )
    return out


def _direct_location_events(
    reading: Reading, reg: Registry, provenance: Provenance
) -> list[LocationEvent]:
    """Preserve a definite direct-object departure as a termination event."""

    out: list[LocationEvent] = []
    for verb in reading.units:
        if verb.sense() != "verb" or not reg.word_in_category(
            _lemma(verb), "location_terminating_verb"
        ):
            continue
        if _negated(reading, verb) or _nonfuture_modal_in_clause(reading, verb, reg):
            continue
        subject = _bound(verb, "subject")
        obj = _bound(verb, "dobj")
        if subject is None or obj is None:
            continue
        if subject.sense() not in ("name", "pronoun"):
            continue
        if subject.sense() == "pronoun" and _bound(subject, "refers") is None:
            continue
        if obj.sense() != "noun" or not reg.word_in_category(
            _lemma(obj), "spatial_reference_noun"
        ):
            continue
        verb_index = reading.units.index(verb)
        obj_index = reading.units.index(obj)
        if obj_index <= verb_index or not any(
            unit.sense() == "article"
            and reg.word_in_category(_lemma(unit), "definite_article")
            for unit in reading.units[verb_index + 1 : obj_index]
        ):
            continue
        out.append(
            LocationEvent(
                provenance=replace(provenance, source="inference/location-frame"),
                event=event_id(reading.sentence_index, verb.uid),
                entity=_lemma(subject),
                place=_lemma(obj),
                effect="terminates",
            )
        )
    return out


def _temporal_governing_verb(reading: Reading, prep: Unit) -> Unit | None:
    """Find one structurally supported predicate for a temporal adjunct.

    A trailing PP often binds its preposition to the predicate's direct object
    because that noun is closer ("sold apples before Monday"). A leading PP
    has no left anchor at all. In either case, a unique same-clause verb is the
    only safe event anchor; when the preposition did bind a noun, that noun
    must be the verb's already-bound direct object.
    """

    anchor = _bound(prep, "anchor")
    if anchor is not None and anchor.sense() == "verb":
        lo, hi = sorted((reading.units.index(anchor), reading.units.index(prep)))
        if any("verb" in unit.features.get("senses", ())
               for unit in reading.units[lo + 1 : hi]):
            return None
        return anchor
    candidates = []
    for verb in reading.units:
        if verb.sense() != "verb" or _crosses_clause_boundary(reading, prep, verb):
            continue
        if anchor is not None and _bound(verb, "dobj") is not anchor:
            continue
        candidates.append(verb)
    return candidates[0] if len(candidates) == 1 else None


def _temporal_relation_subject(
    reading: Reading, prep: Unit, verb: Unit, *, require_fronted_boundary: bool = False
) -> Unit | None:
    """The predicate's bound subject, or one explicit post-adjunct name.

    A sentence-initial time noun is itself a nominal subject candidate, so the
    general obligation binder may conservatively leave ``On Monday, Tom
    worked`` unresolved. For this narrower temporal construction, the comma-
    delimited adjunct supplies an additional boundary: exactly one name or
    resolved pronoun between its object and the predicate is the subject. Two
    candidates still decline.
    """

    obj = _bound(prep, "object")
    if require_fronted_boundary and obj is not None and prep.span[0] < verb.span[0]:
        between = reading.units[reading.units.index(obj) + 1 : reading.units.index(verb)]
        if not any(unit.sense() == "punct" for unit in between):
            return None
    subject = _bound(verb, "subject")
    if subject is not None:
        return subject
    if obj is None or prep.span[0] >= verb.span[0]:
        return None
    between = reading.units[reading.units.index(obj) + 1 : reading.units.index(verb)]
    if not any(unit.sense() == "punct" for unit in between):
        return None
    candidates = [
        unit
        for unit in between
        if unit.sense() in ("name", "pronoun")
        and not (
            unit.sense() == "pronoun" and _bound(unit, "refers") is None
        )
    ]
    return candidates[0] if len(candidates) == 1 else None


def _temporal_verbal_relations(
    reading: Reading, reg: Registry, provenance: Provenance
) -> list[VerbalRelation]:
    """Preserve an exact temporal marker without ordering or arithmetic.

    The existing quantity time label intentionally strips a leading
    preposition. This supplementary relation keeps that marker visible, so
    ``on Monday``, ``before Monday``, and ``by Monday`` no longer become
    indistinguishable evidence. It does not order moments or consume syntax.
    Counted durations remain outside this exact object shape until a duration
    fact can preserve their numeric value.
    """

    relations: list[VerbalRelation] = []
    units = reading.units
    for prep in units:
        if prep.sense() != "preposition":
            continue
        marker = _lemma(prep)
        if not reg.word_in_category(marker, "temporal_preposition"):
            continue
        obj = _bound(prep, "object")
        if (
            obj is None
            or obj.sense() != "noun"
            or "value" in obj.features
            or not reg.word_in_category(_lemma(obj), "timeperiod")
        ):
            continue
        # A preposition's distant nominal binding is not a temporal adjunct
        # when a predicate intervenes. In particular, an infinitival marker
        # must not reach through its complement to that verb's time object.
        lo, hi = sorted((units.index(prep), units.index(obj)))
        if any("verb" in unit.features.get("senses", ()) for unit in units[lo + 1 : hi]):
            continue
        verb = _temporal_governing_verb(reading, prep)
        if verb is None:
            continue
        subject = _temporal_relation_subject(
            reading,
            prep,
            verb,
            require_fronted_boundary=(
                reg.unit_in_category(obj, "named_weekday")
                or reg.unit_in_category(obj, "named_month")
            ),
        )
        if subject is None or subject.sense() not in ("name", "pronoun"):
            continue
        if subject.sense() == "pronoun" and _bound(subject, "refers") is None:
            continue

        roles = [
            role
            for role in _matching_adposition_roles(marker, obj, verb, reg)
            if role.startswith("temporal-")
        ]
        if len(roles) != 1:
            continue
        _, indefinite = _referential_adposition_object(reading, prep, obj, reg)
        relations.append(
            VerbalRelation(
                provenance=provenance,
                entity=_lemma(subject),
                verb=_lemma(verb),
                prep=marker,
                obj=_lemma(obj),
                role=roles[0],
                polarity=not _negated(reading, verb),
                indef_obj=indefinite,
                event=event_id(reading.sentence_index, verb.uid),
            )
        )
    return relations


def _circumstantial_verbal_relations(
    reading: Reading, reg: Registry, provenance: Provenance
) -> list[VerbalRelation]:
    """Preserve one uniquely licensed governed circumstance.

    Accompaniment, instrument, means, manner, cause, and purpose use the same
    exact fact shape. Their distinctions come entirely from the pack's
    ``adposition_roles`` table. If two roles survive, this fold declines rather
    than choosing from the preposition alone.
    """

    relations: list[VerbalRelation] = []
    for prep in reading.units:
        if prep.sense() != "preposition":
            continue
        obj = _bound(prep, "object")
        if obj is None or "value" in obj.features:
            continue
        verb = _temporal_governing_verb(reading, prep)
        if verb is None:
            continue
        marker = _lemma(prep)
        roles = [
            role
            for role in _matching_adposition_roles(marker, obj, verb, reg)
            if not role.startswith(("spatial-", "temporal-"))
        ]
        if len(roles) != 1:
            continue
        subject = _temporal_relation_subject(reading, prep, verb)
        if subject is None or subject.sense() not in ("name", "pronoun"):
            continue
        if subject.sense() == "pronoun" and _bound(subject, "refers") is None:
            continue
        referential, indefinite = _referential_adposition_object(
            reading, prep, obj, reg
        )
        if not referential:
            continue
        relations.append(
            VerbalRelation(
                provenance=provenance,
                entity=_lemma(subject),
                verb=_lemma(verb),
                prep=marker,
                obj=_lemma(obj),
                role=roles[0],
                polarity=not _negated(reading, verb),
                indef_obj=indefinite,
                event=event_id(reading.sentence_index, verb.uid),
            )
        )
    return relations


def _count_provenance(
    prov: Provenance, verb: Unit, subject: Unit, item: Unit, reg: Registry
) -> Provenance:
    """Keep the assertion, but do not infer a transition outside a narrowed frame.

    An absent frame is open. A frame about some other role (e.g. the
    source of a material) cannot license the counted direct object.
    """
    from .patterns import _role_is_proper_name, _unit_in_category, verb_frames

    frames = verb_frames(verb, reg)
    if not any(
        role in frame and frame[role] != inherited
        for category, frame in frames
        for parent in reg.cat_ancestors(category)[1:]
        for role, inherited in reg.selectional_roles.get(parent, {}).items()
        if role in {"actor", "theme"}
    ):
        return prov

    def accepts(category, frame, role, unit):
        number = reg.selectional_role_number(category, role)
        if number and unit.features.get("number") != number:
            return False
        if role == "actor" and _role_is_proper_name(unit, reg):
            return True
        return _unit_in_category(unit, frame[role], reg)

    for category, frame in frames:
        if "actor" in frame and not accepts(category, frame, "actor", subject):
            continue
        if any(role in frame and accepts(category, frame, role, item)
               for role in ("theme", "amount")):
            return prov
    return replace(prov, outside_event_frames=tuple(category for category, _ in frames))


def learn(reading: Reading, reg: Registry) -> list[Fact]:
    from .expense_learning import learn_expenditures, learn_purchase_totals

    expenses = learn_expenditures(reading, reg)
    facts: list[Fact] = learn_purchase_totals(reading, reg)
    purchase_events = {}
    base_prov = Provenance(
        source="fold",
        sentence=reading.sentence_index,
        assumption=reading.assumption,
    )
    time_label = _sentence_time(reading, reg)
    event_times = _deictic_event_times(reading, reg, base_prov)
    spatial_relations = _spatial_verbal_relations(reading, reg, base_prov)
    facts.extend(event_times)
    facts.extend(spatial_relations)
    facts.extend(_location_events_from_spatial(spatial_relations, reg))
    facts.extend(_direct_location_events(reading, reg, base_prov))
    facts.extend(_temporal_verbal_relations(reading, reg, base_prov))
    facts.extend(_circumstantial_verbal_relations(reading, reg, base_prov))

    # value units that found what they quantify: value -> noun. Units a
    # pattern rule consumed are masked (their facts were already emitted with
    # the rule's own semantics — re-extracting duplicates them, the
    # SystemResult double-count bug).
    quantifies: dict[int, Unit] = {}  # noun uid -> value unit
    for unit in reading.units:
        if unit.features.get("pattern_consumed"):
            continue
        if unit.features.get("value_kind") == "count" and unit.sense() != "noun":
            target = _bound(unit, "quantifies")
            if target is not None:
                quantifies[target.uid] = unit

    for verb in reading.units:
        if verb.sense() != "verb":
            continue
        if reg.word_in_category(verb.features.get("fold", ""), "copula"):
            # A copula immediately supporting a progressive verb is an
            # auxiliary, not a claim that its subject belongs to that verb's
            # object class ("is examining a jar" is not "is a jar").
            from .patterns import is_finite_verb_form
            i = reading.units.index(verb)
            following_index = i + 1
            while following_index < len(reading.units) and reading.units[following_index].sense() == "adverb":
                following_index += 1
            if following_index < len(reading.units):
                following = reading.units[following_index]
                if following.sense() == "verb" and not is_finite_verb_form(
                    following.features.get("fold", ""), _lemma(following), reg
                ):
                    continue
        subject = _bound(verb, "subject")
        dobj = _bound(verb, "dobj")
        verb_idx = reading.units.index(verb)
        if subject is None:
            # Fronted non-actual gerund ("Without buying 5 books, Tom went home.")
            # binds no local subject on the gerund; preserve its QualifiedQuantity
            # attributed to the matrix clause's finite subject so the evidence
            # survives for inspection and evidence-backed declines.
            if (
                dobj is not None
                and not verb.features.get("pattern_consumed")
                and not dobj.features.get("pattern_consumed")
                and not _clause_negated(reading, verb, reg)
                and (fronted_qual := _governed_by_nonactual_infinitive(reading, verb_idx, reg)) is not None
            ):
                matrix_subj = next(
                    (
                        s for v2 in reading.units[verb_idx + 1:]
                        if v2.sense() == "verb"
                        and (s := _bound(v2, "subject")) is not None
                        and not (s.sense() == "pronoun" and _bound(s, "refers") is None)
                    ),
                    None,
                )
                if matrix_subj is not None:
                    _emit_qualified_quantity(
                        facts, reading, base_prov, matrix_subj, verb, dobj,
                        fronted_qual, reg, quantifies,
                    )
            elif (
                dobj is not None
                and not verb.features.get("pattern_consumed")
                and not dobj.features.get("pattern_consumed")
                and dobj.features.get("value_kind") == "count"
                and dobj.sense() == "noun"
                and not _clause_negated(reading, verb, reg)
                and verb_idx >= 1
                and reg.word_in_category(_lemma(reading.units[verb_idx - 1]), "veridical_participial_preposition")
                and not _preceded_by_nonexact_modifier(reading, verb, dobj, reg)
                and not _followed_by_nonexact_modifier(reading, dobj, reg)
                and not _is_unconsumed_conditional_clause(reading, reg)
                and not _has_non_episodic_adverb(reading, verb, reg)
                and not _has_exclusion_adjunct(reading, reg)
                and not _in_attitude_complement(reading, verb_idx, reg)
                and not _in_speaker_attribution_scope(reading, verb_idx, reg)
                and not _in_clausal_disjunction(reading, reg)
            ):
                # Veridical fronted participial clause ("After buying 5 apples,
                # Tom walked home."): propagate the matrix clause's resolved
                # finite subject onto the unconsumed veridical gerund event.
                from .patterns import is_finite_verb_form

                if not is_finite_verb_form(verb.features.get("fold", ""), _lemma(verb), reg):
                    comma_idx = next(
                        (
                            ci for ci in range(reading.units.index(dobj) + 1, len(reading.units))
                            if reading.units[ci].surface == ","
                        ),
                        None,
                    )
                    if comma_idx is not None:
                        matrix_pair = next(
                            (
                                (v2, s) for v2 in reading.units[comma_idx + 1:]
                                if v2.sense() == "verb"
                                and (s := _bound(v2, "subject")) is not None
                                and not (s.sense() == "pronoun" and _bound(s, "refers") is None)
                                and reference_from_unit(s).resolved
                            ),
                            None,
                        )
                        if matrix_pair is not None:
                            matrix_v, matrix_subj = matrix_pair
                            v_modals = tuple(_clause_modals(reading, matrix_v))
                            if (
                                not v_modals
                                and not _clause_negated(reading, matrix_v, reg)
                                and not reg.word_in_category(_lemma(matrix_v), "state")
                            ):
                                v_prov = replace(
                                    base_prov,
                                    temporal_perspective=normalize_perspective(matrix_v.surface, reg),
                                )
                                facts.append(
                                    Quantity(
                                        provenance=v_prov,
                                        entity=_lemma(matrix_subj),
                                        entity_ref=reference_from_unit(matrix_subj),
                                        owner=_owner(matrix_subj),
                                        qualifier=_qualifier(matrix_subj),
                                        label=_label(matrix_subj),
                                        measure=_lemma(dobj),
                                        measure_sub_sense=dobj.sub_sense(),
                                        **_partitive_reference_fields(reading, dobj, reg),
                                        measure_qualifier=_qualifier(dobj) or _measure_substance(reading, dobj, reg),
                                        value=float(dobj.features["value"]),
                                        verb=_lemma(verb),
                                        occurrence=reading.sentence_index,
                                        time=None,
                                    )
                                )
            continue
        if _restriction_object(reading, subject, verb, reg):
            continue
        # an UNRESOLVED pronoun subject must not become a fact entity —
        # Quantity(entity='he') would silently poison combined sums; the
        # unmet refers obligation stays a reportable gap instead.
        # Exception: quantified partitive pronoun subjects ("Most/Several/Many/
        # Few of them are rotten / were stolen") emit an Existential over
        # "of them" so holding totals detect unquantified defects/removals.
        if subject.sense() == "pronoun" and _bound(subject, "refers") is None:
            subj_fold = subject.features.get("fold", "")
            subj_idx = reading.units.index(subject)
            if (
                subj_idx >= 2
                and not verb.features.get("pattern_consumed")
                and (
                    reg.word_in_category(subj_fold, "third_person_object_pronoun")
                    or reg.word_in_category(subj_fold, "discourse_group_pronoun")
                )
                and reg.word_in_category(_lemma(reading.units[subj_idx - 1]), "partitive")
                and (
                    reading.units[subj_idx - 2].sense() == "quantifier"
                    or reg.word_in_category(_lemma(reading.units[subj_idx - 2]), "vague_quantity_adjective")
                    or reg.word_in_category(_lemma(reading.units[subj_idx - 2]), "vague_unquantified_determiner")
                )
            ):
                prep_fold = _lemma(reading.units[subj_idx - 1])
                cls_phrase = f"{prep_fold} {subj_fold}"
                part_pol = not _negated(reading, verb)
                pred_name = ""
                if reg.word_in_category(verb.features.get("fold", ""), "copula"):
                    k_adj = verb_idx + 1
                    while k_adj < len(reading.units) and reading.units[k_adj].sense() in {"adverb", "negator"}:
                        k_adj += 1
                    if (
                        k_adj < len(reading.units)
                        and not _crosses_clause_boundary(reading, verb, reading.units[k_adj])
                        and reading.units[k_adj].sense() == "adjective"
                    ):
                        pred_name = _lemma(reading.units[k_adj])
                elif dobj is None:
                    p_aux = verb_idx - 1
                    while p_aux >= 0 and reading.units[p_aux].sense() in {"adverb", "negator"}:
                        p_aux -= 1
                    if p_aux >= 0 and reg.word_in_category(reading.units[p_aux].features.get("fold", ""), "copula"):
                        pred_name = _lemma(verb)
                if pred_name:
                    facts.append(
                        Existential(
                            provenance=base_prov,
                            cls=cls_phrase,
                            pred=pred_name,
                            polarity=part_pol,
                        )
                    )
            elif (
                reg.word_in_category(subj_fold, "indefinite_person_pronoun")
                and dobj is not None
                and "value" not in dobj.features
                and not _negated(reading, verb, reg)
            ):
                # Unspecified third-party agent ("Someone ate/took/stole/ruined
                # his apples"): emit source-holding-contested so prior owner's
                # holding is safely invalidated.
                indef_dobj = dobj
                indef_idx = reading.units.index(dobj)
                src_ent = None
                if (
                    dobj.sense() == "pronoun"
                    and reg.word_in_category(dobj.features.get("fold", ""), "possessive_determiner")
                    and indef_idx + 1 < len(reading.units)
                    and reading.units[indef_idx + 1].sense() == "noun"
                    and "value" not in reading.units[indef_idx + 1].features
                ):
                    ref = _bound(dobj, "refers")
                    if ref is not None:
                        src_ent = _lemma(ref)
                    indef_dobj = reading.units[indef_idx + 1]
                if src_ent is not None and reg.word_in_category(src_ent, "possessive_determiner"):
                    src_ent = None
                if src_ent is None:
                    dobj_ref = reference_from_unit(indef_dobj)
                    if (
                        dobj_ref.owner is not None
                        and dobj_ref.owner.resolved
                        and not reg.word_in_category(dobj_ref.owner.head, "possessive_determiner")
                    ):
                        src_ent = dobj_ref.owner.head
                if src_ent is None and indef_idx > 0:
                    prev_u = reading.units[indef_idx - 1]
                    if prev_u.sense() == "pronoun" and reg.word_in_category(prev_u.features.get("fold", ""), "possessive_determiner"):
                        ref = _bound(prev_u, "refers")
                        if ref is not None:
                            src_ent = _lemma(ref)
                if src_ent is None:
                    raw_own = _owner(indef_dobj)
                    if raw_own and not reg.word_in_category(raw_own, "possessive_determiner"):
                        src_ent = raw_own
                v_lem = _lemma(verb)
                if (
                    reg.word_in_category(v_lem, "passive_removal_verb")
                    or reg.word_in_category(v_lem, "source_claim_or_withhold_verb")
                    or reg.word_in_category(v_lem, "lose")
                    or reg.word_in_category(v_lem, "non_loss_damage_verb")
                ):
                    if src_ent:
                        facts.append(
                            VerbalRelation(
                                provenance=base_prov,
                                entity=src_ent,
                                verb=v_lem,
                                prep="",
                                obj=_lemma(indef_dobj),
                                role="source-holding-contested",
                                polarity=True,
                                event=event_id(reading.sentence_index, verb.uid),
                            )
                        )
                    else:
                        facts.append(
                            Predication(
                                provenance=base_prov,
                                subject=subj_fold,
                                subject_ref=reference_from_unit(subject),
                                verb=v_lem,
                                dobj=_lemma(indef_dobj),
                                dobj_unquantified=True,
                                polarity=True,
                            )
                        )
            continue
        # Tag every fact this clause emits with whether its SUBJECT is scoped by
        # a distributive determiner ('EACH box has 8 pens' -> a genuine
        # per-container rate) vs a specific instance ('bucket B has 30 seeds' ->
        # one bucket's count). saturate's distributive-container-total synth
        # reads this to stop conflating the two into a garbage group total
        # (metadata only; Provenance is not part of any Fact.key()).
        # Only a modal governing this predicate can date its projection.
        # A capacity or possibility supplies no future commitment.
        modals = tuple(_clause_modals(reading, verb))
        perspective_head = modals[0] if len(modals) == 1 else verb
        prov = replace(
            base_prov,
            distributive=_has_distributive_determiner(reading, subject),
            temporal_perspective=normalize_perspective(perspective_head.surface, reg),
            modal=bool(modals),
        )
        polarity = not _negated(reading, verb, reg)
        negated_clause = _clause_negated(reading, verb, reg)
        verb_lemma = _lemma(verb)
        if "transfer_theme_uid" in verb.features and not (negated_clause or prov.modal):
            units_by_id = {u.uid: u for u in reading.units}
            item = units_by_id[verb.features["transfer_theme_uid"]]
            recipient = units_by_id[verb.features["transfer_recipient_uid"]]
            facts.append(Predication(
                provenance=replace(prov, predicate_uid=verb.uid, footprint=(verb.uid, recipient.uid, item.uid)),
                subject=_lemma(subject), subject_ref=reference_from_unit(subject), verb=verb_lemma,
                dobj=_lemma(item), dobj_unquantified=True, transfer_recipient=_lemma(recipient),
            ))
            continue

        consumed = verb.features.get("pattern_consumed") or (
            dobj is not None and dobj.features.get("pattern_consumed")
        )
        if consumed:
            # Preserve the independent predicate of a plain occurrence.
            # A class assertion still needs the complete copular complement.
            if not verb.features.get("phrase_description") or negated_clause or prov.modal:
                continue
            if not (any(reg.word_in_category(verb_lemma, category) for category in (
                    "possession_state", "purchase", "acquire", "sell", "divide", "spend_action_verb",
                    "shopping_activity", "spatial_motion_verb", "participation_light_verb"))
                    or (reg.word_in_category(verb_lemma, "lose")
                        and (dobj is None or dobj.features.get("value") is None)
                        and not _governs_nonactual_infinitive(reading, reading.units.index(verb), reg))
                    or (dobj is not None and (
                        reg.word_in_category(_lemma(dobj), "generic_purchase_collection_noun")
                        or reg.word_in_category(_lemma(dobj), "vague_partitive_quantity_noun")
                    ))
                    or reg.word_in_category(verb.features.get("fold", ""), "copula")):
                continue
            if reg.word_in_category(verb.features.get("fold", ""), "copula"):
                if (dobj is None or dobj.sense() != "noun"
                        or any(u.sense() not in ("punct", "article") for u in
                               reading.units[reading.units.index(dobj)+1:])
                        or not any(reg.word_in_category(attr, "refining_modifier")
                                   for attr in dobj.features.get("fold", "").split()[:1])):
                    continue
        # An infinitival/gerund verb governed by a goal, obligation, prospective,
        # counterfactual, attitude, or speaker-attributed predicate never folds
        # as an unconditional factual Quantity — instead, preserve any counted
        # object as a structured QualifiedQuantity fact so evidence remains
        # inspectable and factual asks produce evidence-backed declines.
        if (qual := _governed_by_nonactual_infinitive(reading, verb_idx, reg)) is not None:
            if not negated_clause:
                _emit_qualified_quantity(facts, reading, prov, subject, verb, dobj, qual, reg, quantifies)
            continue
        if (qual := _in_attitude_complement(reading, verb_idx, reg)) is not None:
            if not negated_clause:
                _emit_qualified_quantity(facts, reading, prov, subject, verb, dobj, qual, reg, quantifies)
            continue
        if (qual := _in_speaker_attribution_scope(reading, verb_idx, reg)) is not None:
            if not negated_clause:
                _emit_qualified_quantity(facts, reading, prov, subject, verb, dobj, qual, reg, quantifies)
            continue
        if (qual := _in_clausal_disjunction(reading, reg)) is not None:
            if not negated_clause:
                _emit_qualified_quantity(facts, reading, prov, subject, verb, dobj, qual, reg, quantifies)
            continue
        if _in_free_relative_scope(reading, verb_idx, reg):
            continue
        if reg.word_in_category(verb_lemma, "interpersonal_encounter"):
            i = reading.units.index(verb)
            if i and reg.word_in_category(_lemma(reading.units[i - 1]), "temporal_before_preposition"):
                # A controlled adjunct needs the host's actor. An unsuccessful
                # attachment must not fall back to the nearest noun.
                continue
            if dobj is not None:
                following = reading.units[reading.units.index(dobj) + 1:]
                if (len(following) > 1 and following[0].sense() == "conjunction"
                        and following[1].sense() in {"name", "pronoun", "article", "noun"}):
                    # This fold represents one object and cannot establish
                    # which member of a coordinated encounter participated.
                    continue
        # An obligation or a possible fit cannot establish an actual capacity.
        # The surface category also covers an unresolved modal/calendar sense.
        if (verb_idx and reg.word_in_category(verb_lemma, "occupancy_capacity_verb")
                and reg.word_in_category(_lemma(reading.units[verb_idx - 1]), "capacity_modal")
                and not reg.word_in_category(_lemma(reading.units[verb_idx - 1]), "stated_capacity_modal")):
            continue
        # Even a partially understood capacity clause cannot assert actual
        # contents. Only the complete capacity readers may quantify it.
        if (modals and reg.word_in_category(_lemma(subject), "bulk_goods_container")
                and reg.word_in_category(verb_lemma, "content_holding_verb")
                and _nonfuture_modal_in_clause(reading, verb, reg)):
            continue
        if dobj is not None and _scoped_amount(reading, verb, dobj, reg):
            # A partitive amount can still be a rate. Keep the substance
            # and denominator together, without inventing a flat event.
            content = _partitive_content_unit(reading, dobj, reg)
            period = _rate_unit(reading, content) if content is not None else None
            if (period and reg.unit_in_category(period, "duration_measure")
                    and "value" not in period.features and polarity and not negated_clause
                    and not (prov.modal or prov.distributive)
                    and not any(u.sense() != "punct" for u in reading.units[reading.units.index(period)+1:])
                    and subject.sense() == "name" and not reference_from_unit(subject).described
                    and not reference_from_unit(dobj).described
                    and _licensed_material(dobj, content, reg)
                    and reg.word_in_category(verb_lemma, "quantity_event_verb")):
                facts.append(Rate(
                    provenance=prov, entity=_lemma(subject), measure=_lemma(dobj),
                    content_ref=reference_from_unit(content), per=_lemma(period),
                    value=dobj.features["value"], verb=verb_lemma, occurrence=reading.sentence_index,
                ))
            continue
        targeted = [e for e in expenses if e.event == verb.uid and e.value is not None
                    and e.basis == "payment"]
        if targeted:
            # Coordinated resource costs are currency events, not one unit
            # of each target noun. Preserve every cost in the ordinary fold
            # as well as its item-scoped expenditure record. A purchase's
            # stated price is NOT a currency acquisition: it stays on the
            # existing purchase/Price path below, never Quantity(verb=buy).
            facts.extend(Quantity(
                provenance=prov, entity=e.entity, measure=e.measure,
                value=e.value, verb=e.verb, occurrence=reading.sentence_index,
                segment=e.position,
                measure_sub_sense=(
                    subs[0]
                    if len(subs := reg.matching_sub_senses(e.measure, "currency")) == 1
                    else None
                ),
            ) for e in targeted)
            continue
        is_state = reg.word_in_category(verb.features.get("fold", ""), "state")
        has_event_polarity = _has_event_polarity(verb_lemma, reg)
        occurrence = None if is_state else reading.sentence_index
        is_purchase_verb = reg.word_in_category(verb_lemma, "purchase")
        counted_stock_event = ((has_event_polarity or reg.word_in_category(verb_lemma, "stock_handling_action"))
                               and not is_state and dobj is not None
                               and dobj.features.get("value_kind") == "count"
                               and reg.word_in_category(_lemma(dobj), "inventory_item"))
        if counted_stock_event and _nonadditive_item_list(reading, dobj, reg):
            continue
        if (is_purchase_verb or counted_stock_event) and not negated_clause and not reg.word_in_category(
            verb_lemma, "purchase_request"
        ):
            event = subject_event_attribution(reading, subject, verb, reg, "stock-movement")
            if event is not None:
                prov = replace(prov, attribution=event)
                if is_purchase_verb:
                    purchase_events[verb.uid] = event
        is_price_verb = reg.word_in_category(verb_lemma, "price_verb")
        dobj_is_currency = (
            dobj is not None
            and dobj.features.get("value_kind") == "count"
            and dobj.sense() == "noun"
            and reg.word_in_category(_lemma(dobj), "currency_unit")
        )
        if is_price_verb and dobj_is_currency:
            # "ITEM cost(s) $PRICE each" — the ITEM is the SUBJECT (not the
            # object of buy, increment 10's shape) and 'cost' carries the
            # price itself as its dobj. The trailing distributive 'each'
            # (_is_rate's existing quantifier scan) is what makes this a
            # PER-UNIT price rather than an unbuilt lump-sum/rate reading
            # (_rate_unit not None means a 'per NOUN' marker instead —
            # different semantics, left alone). "Each ITEM costs $PRICE" —
            # the SAME distributive quantifier, but scoped over the subject
            # noun itself rather than trailing the price — is structurally
            # equivalent (_has_distributive_determiner) and gets the
            # identical Price fact. Either way 'cost' + a currency dobj is
            # NEVER a holding: a price statement always skips the generic
            # Quantity fallback below, priced or not.
            #
            # "A pound of coffee beans costs $2.50" / "4 pounds of coffee
            # beans cost $10 each" (mining candidate
            # modal-spend-measure-price): 'of' binds the subject to the
            # ITEM (coffee beans), never the MEASURE the price is actually
            # PER (pound) — `_measure_partitive_anchor` finds that measure
            # noun structurally. A BARE (uncounted) measure anchor is
            # itself the per-unit signal ("a pound", the indefinite
            # singular reading — no trailing 'each' exists to detect in
            # this shape at all); a COUNTED anchor ("4 pounds") still needs
            # the ordinary 'each'/distributive trigger above. Either way
            # the emitted Price is keyed on the MEASURE noun, not the item,
            # so it lines up with the purchase premise's own
            # Quantity.measure (unwidened, increment 10).
            measure_anchor = _measure_partitive_anchor(reading, subject, reg)
            is_bare_measure_price = (
                measure_anchor is not None
                and measure_anchor.features.get("value_kind") != "count"
            )
            if (
                (_is_rate(reading, dobj, reg=reg) and _rate_unit(reading, dobj) is None)
                or _has_distributive_determiner(reading, subject)
                or is_bare_measure_price
                # mining candidate generic-unit-price-premises: an
                # indefinite-singular generic subject ("A book costs $5")
                # is itself per-unit evidence with no trailing 'each' to
                # detect at all.
                or _has_indefinite_singular_determiner(reading, subject, reg)
                # mining candidate that-relative-clause-binding: "5 toys
                # THAT EACH cost $3" — subject is bound across the 'that'
                # clause (obligations.py), but the floating 'each' itself
                # can't reach back the same way (see
                # _relative_clause_distributive_price's docstring).
                or _relative_clause_distributive_price(reading, subject, verb)
            ):
                price_item = (
                    _lemma(measure_anchor) if measure_anchor is not None else _lemma(subject)
                )
                price_item_qualifier = (
                    _qualifier(measure_anchor)
                    if measure_anchor is not None
                    else _qualifier(subject)
                )
                facts.append(
                    Price(
                        provenance=prov,
                        item=price_item,
                        qualifier=price_item_qualifier,
                        value=float(dobj.features["value"]),
                        verb=verb_lemma,
                        occurrence=occurrence,
                    )
                )
            continue
        is_copular_price = (
            verb_lemma == "be"
            and dobj_is_currency
            and subject.sense() == "noun"
            and subject.features.get("number") == "plural"
        )
        if (
            is_copular_price
            and _is_rate(reading, dobj, reg=reg)
            and _rate_unit(reading, dobj) is None
        ):
            # "ITEM(s) are $PRICE each" — the copular twin of the price_verb
            # branch above: 'be' (the state category) with a PLURAL common
            # noun subject and a currency dobj, followed by the same
            # distributive 'each' structure (_is_rate/_rate_unit UNWIDENED,
            # _rate_unit None ruling out a 'per NOUN' rate reading instead).
            # Emit the Price fact keyed on the subject and skip the fold
            # entirely for THIS shape only. Any 'be'+currency-dobj sentence
            # missing a piece of this gate (no 'each', singular subject, a
            # 'per NOUN' rate marker) is untouched — it falls through to the
            # existing state-verb Quantity/Membership/Predication path below,
            # exactly as before this change.
            facts.append(
                Price(
                    provenance=prov,
                    item=_lemma(subject),
                    qualifier=_qualifier(subject),
                    value=float(dobj.features["value"]),
                    verb=verb_lemma,
                    occurrence=occurrence,
                )
            )
            continue
        # Arrival predicates may still bind a counted direct object
        # syntactically ("arrived 60 pantries").  Their specialized readers
        # can preserve spatial or temporal semantics, but the generic fold
        # must not turn that object into an arithmetic holding/event quantity.
        # Keep this boundary deliberately narrower than
        # `non_quantity_object_verb`: copular and dimension surfaces also live
        # there and legitimately fold counted complements elsewhere.
        if (
            dobj is not None
            and dobj.features.get("value_kind") == "count"
            and dobj.sense() == "noun"
            and reg.word_in_category(verb_lemma, "arrival_motion_verb")
            and not (
                reg.word_in_category(verb_lemma, "motion_comparison_verb")
                and reg.word_in_category(
                    _lemma(dobj), "motion_comparison_measure"
                )
            )
        ):
            continue
        # A quantifier inside a component phrase distributes the parts,
        # never the host. Conjuncts also have independent quantifier scope.
        tail = reading.units[reading.units.index(dobj) + 1:] if dobj is not None else ()
        has_parts = (len(tail) >= 2
                     and reg.word_in_category(_lemma(tail[0]), "component_attachment_preposition")
                     and tail[1].sense() == "noun" and "value" in tail[1].features)
        # An explicitly dated observation owns its adjunct. A demonstrative
        # day part is not the denominator of a per-unit rate.
        observation = None
        if (tail and dobj.features.get("value_kind") == "count"
                and reg.word_in_category(verb_lemma, "quantity_event_verb")
                and sum(u.sense() == "verb" for u in reading.units) == 1
                and not any(u.sense() == "time" or reg.unit_in_category(u, "timeperiod")
                            for u in reading.units[:reading.units.index(verb)])):
            observation = trailing_time(tail, reg)
            account_time(reading, tail, observation)
        dobj_is_rate = dobj is not None and not has_parts and not observation and _is_rate(
            reading, dobj, stop_at_list_boundary=True, reg=reg
        )
        dobj_is_counted_noun = (
            dobj is not None
            and dobj.features.get("value_kind") == "count"
            and dobj.sense() == "noun"
        )
        # A declined construction must not reappear as an unscoped quantity.
        # Keep distributed sites, labelled sites and explicitly located actions.
        if dobj_is_counted_noun:
            # A rejected metric adjustment cannot be rescued as an unrelated
            # event. Its unaccounted amount also blocks an opening-only answer.
            if reg.unit_in_category(subject, "holding_metric"):
                from .patterns import is_finite_verb_form
                if not is_finite_verb_form(verb.features.get("fold", ""), verb_lemma, reg):
                    continue
            # Out-of-scope preferences (including modals) are never events.
            if reg.word_in_category(verb_lemma, "quantity_preference_predicate"):
                continue
            # A failed placement cannot silently lose its destination.
            if reg.word_in_category(verb_lemma, "placement_quantity_verb") and any(
                u.sense() == "preposition" and reg.unit_in_category(u, "quantity_location_preposition")
                and (_bound(u, "anchor") is dobj or _bound(u, "anchor") is verb)
                for u in tail
            ):
                continue
            # A reporting boundary governs the count. If its specialised
            # reading failed, a bare fold cannot drop that boundary.
            boundary = [u for u in tail if u.sense() != "article"]
            if any(reg.unit_in_category(head, "period_end_boundary_noun")
                   and reg.unit_in_category(link, "partitive")
                   and (reg.unit_in_category(period, "reporting_period_unit")
                        or reg.unit_in_category(period, "reporting_time_marker"))
                   for head, link, period in zip(boundary, boundary[1:], boundary[2:])):
                continue
            if (reg.word_in_category(verb_lemma, "locative_complement_verb")
                    and not _has_placement_complement(reading, verb, dobj, reg)):
                continue
            if (reg.word_in_category(verb_lemma, "container_content_state_verb")
                    and reg.word_in_category(_lemma(subject), "quantity_site_location")
                    and reg.word_in_category(_lemma(dobj), "quantity_event_participant")
                    and not prov.distributive):
                from .patterns import is_referential_entity

                if not is_referential_entity(
                    reading, subject, reg, bare_reference_category="bare_pp_object"
                ):
                    continue
        # In a measured acquisition the verb selects the substance, not
        # the unit. A rejected reading cannot become a count of units.
        if (dobj_is_counted_noun and reg.word_in_category(_lemma(dobj), "resource_measure_unit")
                and reg.word_in_category(verb_lemma, "measured_acquisition_verb")):
            material = _measure_substance(reading, dobj, reg)
            frames = reg.selectional_frames(verb_lemma, ("measured_acquisition_verb",))
            if material and frames and not any(
                "theme" in frame and reg.word_in_category(material, frame["theme"])
                for _, frame in frames
            ):
                continue
        if not dobj_is_rate and dobj_is_counted_noun:
            compound_span = _compound_rate_span(reading, dobj, reg)
            if compound_span is not None and float(compound_span.features["value"]) != 0:
                # "reads 8 pages in 20 minutes" — a COMPOUND rate (an
                # amount over an elapsed span), rather than the simple
                # per-unit article form below. Same Rate fact kind, same
                # USE-GATED value-accounting discipline (guards.py's
                # rate_values + log.uses_value gate, not mere existence —
                # neither this branch nor the article one marks its units
                # `pattern_consumed`): the forward rate-span consumer
                # reads it going forward (value/per x span), the inverse
                # consumer (rate-span-inverse) reads it going backward
                # (a question-stated target ÷ value). Never a holding —
                # a compound rate is not a balance.
                numerator = float(dobj.features["value"])
                denominator = float(compound_span.features["value"])
                if not _feasible_activity_rate(verb_lemma, dobj, compound_span, reg):
                    continue
                facts.append(
                    Rate(
                        provenance=prov,
                        entity=_lemma(subject),
                        measure=_lemma(dobj),
                        per=_lemma(compound_span),
                        value=numerator / denominator,
                        verb=verb_lemma,
                        occurrence=occurrence,
                        numerator=numerator,
                        denominator=denominator,
                    )
                )
                continue  # never a holding — no plain quantity from a compound rate
        if dobj_is_rate:
            unit_noun = _rate_unit(reading, dobj)
            if (
                unit_noun is not None
                and dobj.features.get("value_kind") == "count"
                and dobj.sense() == "noun"
            ):
                if not _feasible_activity_rate(verb_lemma, dobj, unit_noun, reg):
                    continue
                # the article/per form is a RATE FACT ("$18 an hour"); it
                # never folds into holdings, but the rate-span consumer can
                # multiply it.
                facts.append(
                    Rate(
                        provenance=prov,
                        entity=_lemma(subject),
                        measure=_lemma(dobj),
                        per=_lemma(unit_noun),
                        value=float(dobj.features["value"]),
                        verb=verb_lemma,
                        occurrence=occurrence,
                    )
                )
                continue  # never a holding — no plain quantity from a rate
            price_value = (
                _price_each_value(
                    reading, dobj, reg, stop_at_list_boundary=is_purchase_verb
                )
                if dobj.features.get("value_kind") == "count" and dobj.sense() == "noun"
                else None
            )
            if (
                price_value is None
                and dobj.features.get("value_kind") == "count"
                and dobj.sense() == "noun"
            ):
                # mining candidate generic-unit-price-premises: "buys 5
                # toys WHICH EACH cost $3" — the floating-each-BEFORE-the-
                # verb order _price_each_value's own scan (currency-then-
                # quantifier) cannot see, since here the quantifier
                # precedes the price_verb instead of following the price.
                # `_is_rate` already flagged this dobj as a rate/
                # distributive shape because a bare 'each' trails it
                # somewhere in the clause (the SAME signal the recipient-
                # count reading below uses) — tried only after the
                # ordinary trailing-each reading has already declined, so
                # it never shadows it, and only when this narrow price
                # shape actually matches (see _relative_clause_each_price)
                # does it pre-empt the recipient-count fallback.
                price_value = _relative_clause_each_price(reading, dobj, reg)
            if price_value is None:
                # mining candidate distributive-each-totals (event half):
                # 'gave 4 stickers EACH to 3 friends' — no currency noun
                # means this isn't a per-unit PRICE; check whether it is
                # instead a per-RECIPIENT event total (a distinct counted
                # noun, the recipient count, trailing within this same
                # clause). Declines (no fact, value unaccounted — exactly
                # today's behavior) whenever that recipient count is
                # absent or ambiguous, e.g. "2 notebooks for EACH of his
                # children" (no counted noun at all after the quantifier)
                # or a genuinely unbuilt multi-recipient list.
                recipient_count = (
                    _distributive_event_recipient_count(reading, dobj, reg)
                    if reg.word_in_category(verb_lemma, "transfer_out")
                    and dobj.features.get("value_kind") == "count" and dobj.sense() == "noun"
                    else None
                )
                if recipient_count is not None and not negated_clause:
                    facts.append(
                        Quantity(
                            provenance=prov,
                            entity=_lemma(subject),
                            entity_ref=reference_from_unit(subject),
                            owner=_owner(subject),
                            qualifier=_qualifier(subject),
                            label=_label(subject),
                            measure=_lemma(dobj),
                            measure_sub_sense=dobj.sub_sense(),
                            **_partitive_reference_fields(reading, dobj, reg),
                            measure_qualifier=(
                                _qualifier(dobj) or _measure_substance(reading, dobj, reg)
                            ),
                            value=float(dobj.features["value"]) * recipient_count,
                            verb=verb_lemma,
                            occurrence=occurrence,
                            time=time_label,
                        )
                    )
                continue
            # "N ITEM at/for $PRICE each" — the ITEM is a genuine purchased
            # COUNT (unlike the day-rate case), so it falls through to the
            # normal condensed-count Quantity emission below; the price is
            # its own fact, read only when the purchase-total consumer
            # actually multiplies it (guards._fact_values_by_sentence).
            facts.append(
                Price(
                    provenance=prov,
                    item=_lemma(dobj),
                    qualifier=_qualifier(dobj) or _measure_substance(reading, dobj, reg),
                    value=price_value,
                    verb=verb_lemma,
                    occurrence=occurrence,
                )
            )
        dobj_is_count = (
            dobj is not None
            and dobj.features.get("value_kind") == "count"
            and dobj.sense() == "noun"
        )
        # A coordinated quantitative event is one semantic clause.  When its
        # later bare-count conjunct is structurally visible but the verb has
        # no declared event polarity, the conjunct recovery contract cannot
        # account for the whole clause.  Withhold the first count as well:
        # retaining only that easy prefix would turn an explicit partial read
        # into an apparently usable event fact.  Polarity-tagged events use
        # the established sibling recovery below; states remain governed by
        # their own holding semantics.
        has_unrecoverable_bare_conjunct = (
            dobj_is_count
            and not is_state
            and not has_event_polarity
            and bool(_conjoined_bare_number_events(reading, reg, dobj))
        )
        flat_price_value = None
        if (
            is_purchase_verb
            and not dobj_is_rate
            and dobj is not None
            and dobj.sense() == "noun"
            and (not dobj_is_count or float(dobj.features["value"]) == 1.0)
        ):
            # a SINGULAR purchased item — no explicit count at all ("a
            # hat") or an explicit quantity of exactly 1 ("1 computer
            # game") — makes a flat 'for $N' unambiguous (qty 1, so
            # total == each); qty > 1 stays unbuilt (total-vs-each is
            # genuinely ambiguous there).
            flat_price_value = _flat_purchase_price(reading, dobj, reg)
        if dobj_is_count and _followed_by_comparative(reading, dobj, reg):
            # "7 years older than Jessica" — a comparative difference, not an
            # absolute holding. Emit nothing here; the comparative rules own the
            # Relation, and where they don't fire this stays a safe decline.
            pass
        elif dobj_is_count and _dobj_owned_by_later_qualified_verb(reading, verb_idx, dobj, reg):
            # The embedded qualified verb owns `dobj` and emits the single
            # canonical QualifiedQuantity; do not double-fold on the matrix verb.
            pass
        elif dobj_is_count and (
            _governs_nonactual_infinitive(reading, verb_idx, reg)
            or reg.word_in_category(verb_lemma, "privative_absence_verb")
            or reg.word_in_category(verb_lemma, "replacement_neutral_verb")
            or any(
                reg.word_in_category(_lemma(m), "capacity_modal")
                and not reg.word_in_category(_lemma(m), "ability_modal")
                for m in modals
            )
            or _has_transfer_source_complement(reading, verb, dobj, reg)
            or _preceded_by_nonexact_modifier(reading, verb, dobj, reg)
            or _followed_by_nonexact_modifier(reading, dobj, reg)
            or _is_unconsumed_conditional_clause(reading, reg)
            or _has_non_episodic_adverb(reading, verb, reg)
            or _has_exclusion_adjunct(reading, reg)
        ):
            # Preserve conditional, counterfactual, non-actual, epistemic,
            # approximate, and modal propositions as QualifiedQuantity evidence
            # while keeping them strictly out of unconditional Quantity folds.
            if not negated_clause:
                approx_marker = (
                    _preceded_by_nonexact_modifier(reading, verb, dobj, reg)
                    or _followed_by_nonexact_modifier(reading, dobj, reg)
                )
                qual_obj = (
                    _is_unconsumed_conditional_clause(reading, reg)
                    or _governs_nonactual_infinitive(reading, verb_idx, reg)
                    or _has_non_episodic_adverb(reading, verb, reg)
                    or (
                        ClauseQualification("approximate", approx_marker)
                        if approx_marker
                        else None
                    )
                    or (
                        ClauseQualification("nonactual", _lemma(m))
                        if (
                            m := next(
                                (
                                    mm for mm in modals
                                    if reg.word_in_category(_lemma(mm), "capacity_modal")
                                    and not reg.word_in_category(_lemma(mm), "ability_modal")
                                ),
                                None,
                            )
                        ) is not None
                        else None
                    )
                )
                if qual_obj is not None:
                    _emit_qualified_quantity(facts, reading, prov, subject, verb, dobj, qual_obj, reg, quantifies)
            if (
                not negated_clause
                and not _is_unconsumed_conditional_clause(reading, reg)
                and (src_pair := _transfer_source_complement(reading, verb, dobj, reg)) is not None
            ):
                src_prep, src_obj = src_pair
                src_entity = _lemma(src_obj)
                if src_obj.sense() == "pronoun":
                    ref = _bound(src_obj, "refers")
                    if ref is not None:
                        src_entity = _lemma(ref)
                facts.append(
                    VerbalRelation(
                        provenance=prov,
                        entity=src_entity,
                        verb=verb_lemma,
                        prep=_lemma(src_prep),
                        obj=_lemma(dobj),
                        role="source-holding-contested",
                        polarity=True,
                        event=event_id(reading.sentence_index, verb.uid),
                    )
                )
        elif dobj_is_count and not has_unrecoverable_bare_conjunct:
            # condensed counted noun ("3 apples") — a negated clause ("Tom
            # does NOT have 5 apples") declines this contribution entirely
            # rather than fold the stated count as a real holding.
            if not negated_clause:
                # Multi-denomination cash holdings ("10 $20 and 3 $5 bills",
                # "7 one-dollar bills, 4 five-dollar bills, ..."): emit one
                # BatchEvidence component per denominated bill group instead of
                # colliding Quantity facts on the same (entity, currency, verb).
                if is_state and dobj.features.get("denominated_cashtoken"):
                    try:
                        dobj_idx = reading.units.index(dobj)
                    except ValueError:
                        dobj_idx = -1
                    denom_siblings = []
                    if dobj_idx >= 0:
                        for sib in reading.units[dobj_idx + 1:]:
                            if sib.sense() == "verb" or sib.surface in (".", "?", "!"):
                                break
                            if (
                                sib.features.get("denominated_cashtoken")
                                and _lemma(sib) == _lemma(dobj)
                            ):
                                denom_siblings.append(sib)
                    if denom_siblings:
                        for bill_unit in (dobj, *denom_siblings):
                            facts.append(
                                BatchEvidence(
                                    provenance=prov,
                                    kind="denominated-cash-component",
                                    entity=_lemma(subject),
                                    measure=_lemma(bill_unit),
                                    value=float(bill_unit.features["value"]),
                                    per_member=float(bill_unit.features.get("denomination_count", 1.0)),
                                    subtotal=float(bill_unit.features.get("denomination_value", bill_unit.features["value"])),
                                    position=bill_unit.span[0],
                                )
                            )
                        continue
                count_prov = prov if is_state else _count_provenance(prov, verb, subject, dobj, reg)
                # Date a container snapshot before admission. A later observation
                # of the same contents can have a different value. Do not stamp
                # other predicates or extrapolate from the temporal ordering.
                count_time = observation.label if observation else time_label
                if (is_state and not count_time and len(event_times) == 1
                        and reg.unit_in_category(subject, "quantity_interior_location")
                        and reg.word_in_category(verb_lemma, "container_content_state_verb")):
                    point = event_times[0]
                    if (point.event == event_id(reading.sentence_index, verb.uid)
                            and point.entity == _lemma(subject) and point.obj == _lemma(dobj)):
                        count_time = point.marker
                facts.append(
                    Quantity(
                        provenance=replace(count_prov, temporal=observation) if observation else count_prov,
                        entity=_lemma(subject),
                        entity_ref=reference_from_unit(subject),
                        owner=_owner(subject),
                        qualifier=_qualifier(subject),
                        label=_label(subject),
                        measure=_lemma(dobj),
                        measure_sub_sense=dobj.sub_sense(),
                        **_partitive_reference_fields(reading, dobj, reg),
                        measure_qualifier=_qualifier(dobj) or _measure_substance(reading, dobj, reg),
                        value=float(dobj.features["value"]),
                        verb=verb_lemma,
                        occurrence=occurrence,
                        time=count_time,
                        measurement_axis=_observed_axis(reading, dobj, reg) if is_state else None,
                    )
                )
                if flat_price_value is not None:
                    facts.append(
                        Price(
                            provenance=prov,
                            item=_lemma(dobj),
                            qualifier=_qualifier(dobj),
                            value=flat_price_value,
                            verb=verb_lemma,
                            occurrence=occurrence,
                        )
                    )
                if (
                    is_purchase_verb
                    or is_state
                    or (not is_state and has_event_polarity)
                ):
                    # "buys A at $X each, B, and C at $Z each" (purchase
                    # verbs), "has A and B" / "owns X, Y, and Z" (state
                    # verbs), or "found 7 apples and 6 oranges" / "lost 3
                    # pens, 2 pencils, and a ruler" (any OTHER polarity-
                    # tagged event verb, acquire/lose and their
                    # subcategories) — the dobj obligation only bound the
                    # FIRST item; recover the conjoined siblings via the
                    # SAME segmentation increment 11 built for purchase
                    # lists and fold each as its own Quantity, signed
                    # downstream by the verb's own category polarity
                    # exactly like the first item already is. An event verb
                    # with NO polarity category ('want'/'need' — see
                    # _has_event_polarity) still declines: only a
                    # purchase verb's siblings ever emit a Price.
                    #
                    # is_event (mining candidate conjoined-event-conjuncts):
                    # a non-state, polarity-tagged verb — purchase is a
                    # member via its `acquire` ancestor, so this is the SAME
                    # gate `_has_event_polarity` already applies, not a new
                    # word list. Each such conjunct gets its own `segment`
                    # index so two conjuncts that land on the SAME
                    # entity/measure ("sold 3 boxes to her aunt and 4 boxes
                    # to her uncle" — one item noun repeated) are distinct
                    # Quantity facts instead of colliding at fold time
                    # (model.Quantity.key() now includes `segment`). STATE
                    # conjuncts are untouched (segment stays None): a
                    # same-key value disagreement between two holdings is a
                    # genuine conflict, not a list of events to sum.
                    is_event = not is_state and _has_event_polarity(verb_lemma, reg)
                    # `dobj` itself occasionally mis-binds to a TIMEPERIOD
                    # noun ("lost 4 last week" reading 'week' as the counted
                    # item — a pre-existing, unrelated parse gap, not this
                    # candidate's to fix). Inheriting THAT as a real item
                    # measure is unsound, so segment differentiation stays
                    # OFF for this shape only: the conjuncts keep colliding
                    # exactly as they did before this candidate (decline-
                    # safe), rather than this candidate turning a pre-
                    # existing mis-parse's safety-net collision into a
                    # confident wrong.
                    is_event_segmented = is_event and not reg.word_in_category(
                        _lemma(dobj), "timeperiod"
                    )
                    conjunct_segment = 0
                    for item, item_qty, price_value in _conjoined_purchase_items(
                        reading, reg, dobj, allow_relative_price=is_purchase_verb
                    ):
                        conjunct_segment += 1
                        facts.append(
                            Quantity(
                                provenance=prov if is_state else _count_provenance(prov, verb, subject, item, reg),
                                entity=_lemma(subject),
                                entity_ref=reference_from_unit(subject),
                                owner=_owner(subject),
                                qualifier=_qualifier(subject),
                                label=_label(subject),
                                measure=_lemma(item),
                                measure_sub_sense=item.sub_sense(),
                                **_partitive_reference_fields(reading, item, reg),
                                measure_qualifier=_qualifier(item) or _measure_substance(reading, item, reg),
                                value=item_qty,
                                verb=verb_lemma,
                                occurrence=occurrence,
                                time=time_label,
                                segment=conjunct_segment if is_event_segmented else None,
                            )
                        )
                        if is_purchase_verb and price_value is not None:
                            facts.append(
                                Price(
                                    provenance=prov,
                                    item=_lemma(item),
                                    qualifier=_qualifier(item) or _measure_substance(reading, item, reg),
                                    value=price_value,
                                    verb=verb_lemma,
                                    occurrence=occurrence,
                                )
                            )
                    if is_event:
                        # "sold 5 last week and 7 this week" — mining
                        # candidate event-goal-progress-inheritance: a
                        # sibling conjunct stating NO item noun of its own
                        # (bare number, optional bare temporal modifier)
                        # inherits `dobj`'s own measure — same entity/verb,
                        # signed downstream by the SAME category polarity as
                        # the first occurrence. Never fires where
                        # `_conjoined_purchase_items` already emitted a fact
                        # for the segment — see `_conjoined_bare_number_
                        # events`'s docstring for the mutual-exclusion gate.
                        # `conjunct_segment` keeps counting up from the
                        # purchase-item loop above so every conjunct in the
                        # sentence — named item or bare value — carries a
                        # unique segment.
                        for bare_value in _conjoined_bare_number_events(
                            reading,
                            reg,
                            dobj,
                            allow_additive_comparative=True,
                        ):
                            conjunct_segment += 1
                            facts.append(
                                Quantity(
                                    provenance=count_prov,
                                    entity=_lemma(subject),
                                    entity_ref=reference_from_unit(subject),
                                    owner=_owner(subject),
                                    qualifier=_qualifier(subject),
                                    label=_label(subject),
                                    measure=_lemma(dobj),
                                    measure_sub_sense=dobj.sub_sense(),
                                    **_partitive_reference_fields(reading, dobj, reg),
                                    measure_qualifier=_qualifier(dobj) or _measure_substance(reading, dobj, reg),
                                    value=bare_value,
                                    verb=verb_lemma,
                                    occurrence=occurrence,
                                    time=time_label,
                                    segment=(
                                        conjunct_segment if is_event_segmented else None
                                    ),
                                )
                            )
        elif flat_price_value is not None:
            # "a hat for $10" — a FLAT-priced purchase item with no
            # explicit count and no distributive 'each': a single unit at
            # the stated total price, so the purchase-total consumer's
            # sum-over-priced-quantities (qty=1 × price) covers it
            # unchanged. Order-independent: recover any conjoined siblings
            # exactly as the counted-dobj branch above does. A negated
            # clause declines this contribution, same as the counted case.
            if not negated_clause:
                facts.append(
                    Quantity(
                        provenance=prov,
                        entity=_lemma(subject),
                        entity_ref=reference_from_unit(subject),
                        owner=_owner(subject),
                        qualifier=_qualifier(subject),
                        label=_label(subject),
                        measure=_lemma(dobj),
                        measure_sub_sense=dobj.sub_sense(),
                        **_partitive_reference_fields(reading, dobj, reg),
                        measure_qualifier=_qualifier(dobj) or _measure_substance(reading, dobj, reg),
                        value=1.0,
                        verb=verb_lemma,
                        occurrence=occurrence,
                        time=time_label,
                    )
                )
                facts.append(
                    Price(
                        provenance=prov,
                        item=_lemma(dobj),
                        qualifier=_qualifier(dobj),
                        value=flat_price_value,
                        verb=verb_lemma,
                        occurrence=occurrence,
                    )
                )
                # is_purchase_verb is always True on this branch (only path
                # to a flat price), so `segment` differentiates conjunct
                # siblings here the SAME way as the counted-dobj branch
                # above — see conjoined-event-conjuncts' mechanism on
                # Quantity.segment. Same timeperiod-mis-binding guard as
                # that branch (dobj here is a bare singular item noun, not
                # normally a temporal noun, but the guard costs nothing and
                # keeps the two branches' safety identical).
                flat_price_segmented = not reg.word_in_category(_lemma(dobj), "timeperiod")
                for conjunct_segment, (item, item_qty, price_value) in enumerate(
                    _conjoined_purchase_items(reading, reg, dobj, allow_relative_price=True), start=1
                ):
                    facts.append(
                        Quantity(
                            provenance=prov,
                            entity=_lemma(subject),
                            entity_ref=reference_from_unit(subject),
                            owner=_owner(subject),
                            qualifier=_qualifier(subject),
                            label=_label(subject),
                            measure=_lemma(item),
                            measure_sub_sense=item.sub_sense(),
                            **_partitive_reference_fields(reading, item, reg),
                            measure_qualifier=_qualifier(item) or _measure_substance(reading, item, reg),
                            value=item_qty,
                            verb=verb_lemma,
                            occurrence=occurrence,
                            time=time_label,
                            segment=conjunct_segment if flat_price_segmented else None,
                        )
                    )
                    if price_value is not None:
                        facts.append(
                            Price(
                                provenance=prov,
                                item=_lemma(item),
                                qualifier=_qualifier(item),
                                value=price_value,
                                verb=verb_lemma,
                                occurrence=occurrence,
                            )
                        )
        elif dobj is not None and dobj.uid in quantifies:
            # a value bound to dobj via a separate value unit ("has 5 of
            # them", "got 5 more apples") — same negated-clause decline as
            # the two branches above. An additive "more" between value and
            # noun ("5 more apples") is only folded on polarity-tagged event
            # verbs (never state verbs, where "has 5 more apples" is an
            # elided comparison standard).
            value_unit = quantifies[dobj.uid]
            additive_event_ok = (
                not _separated_by_additional_marker(reading, value_unit, dobj, reg)
                or (not is_state and has_event_polarity)
            )
            if (
                not negated_clause
                and additive_event_ok
                and not _dobj_owned_by_later_qualified_verb(reading, verb_idx, dobj, reg)
                and not _governs_nonactual_infinitive(reading, verb_idx, reg)
                and not any(
                    reg.word_in_category(_lemma(m), "capacity_modal")
                    and not reg.word_in_category(_lemma(m), "ability_modal")
                    for m in modals
                )
                and not _has_transfer_source_complement(reading, verb, dobj, reg)
                and not _preceded_by_nonexact_modifier(reading, verb, value_unit, reg)
                and not _followed_by_nonexact_modifier(reading, dobj, reg)
                and not _is_unconsumed_conditional_clause(reading, reg)
                and not _has_non_episodic_adverb(reading, verb, reg)
                and not _has_exclusion_adjunct(reading, reg)
            ):
                facts.append(
                    Quantity(
                        provenance=prov,
                        entity=_lemma(subject),
                        entity_ref=reference_from_unit(subject),
                        owner=_owner(subject),
                        qualifier=_qualifier(subject),
                        label=_label(subject),
                        measure=_lemma(dobj),
                        measure_sub_sense=dobj.sub_sense(),
                        **_partitive_reference_fields(reading, dobj, reg),
                        measure_qualifier=_qualifier(dobj) or _measure_substance(reading, dobj, reg),
                        value=float(value_unit.features["value"]),
                        verb=verb_lemma,
                        occurrence=occurrence,
                        time=time_label,
                    )
                )
            elif (
                not negated_clause
                and additive_event_ok
                and not _dobj_owned_by_later_qualified_verb(reading, verb_idx, dobj, reg)
            ):
                approx_marker = (
                    _preceded_by_nonexact_modifier(reading, verb, value_unit, reg)
                    or _followed_by_nonexact_modifier(reading, dobj, reg)
                )
                qual_q = (
                    _is_unconsumed_conditional_clause(reading, reg)
                    or _governs_nonactual_infinitive(reading, verb_idx, reg)
                    or _has_non_episodic_adverb(reading, verb, reg)
                    or (ClauseQualification("approximate", approx_marker) if approx_marker else None)
                )
                if qual_q is not None:
                    _emit_qualified_quantity(facts, reading, prov, subject, verb, dobj, qual_q, reg, quantifies)
        elif verb_lemma == "be" and dobj is not None and dobj.sense() == "noun":
            # A QUALIFIED compound complement ("a Czech choral conductor") is a
            # CONJUNCTION of predicates, and only some conjuncts survive under
            # each polarity:
            #   positive: the full phrase holds, the bare head holds (a
            #     chocolate cake IS a cake — the compound-keeps-head contract),
            #     and a modifier may be split out ALONE, or dropped from the
            #     phrase, only when it is INTERSECTIVE ("Czech" ⊨ a Czech;
            #     "guard" in 'guard dog' ⊭ a guard) — opt-in via the
            #     `intersective_modifier` category (a structural NAME; the
            #     member words live in packs; a registry that never declares
            #     it gets full-phrase + head, nothing split).
            #   negative: ¬(A ∧ B) licenses neither ¬A nor ¬B — ONLY the full
            #     phrase is denied. The old code emitted ¬head ("Rex is not a
            #     chocolate dog" minted ¬dog), a latent wrong no benchmark
            #     could see because verdicts never commit.
            member = _lemma(subject)
            head = _lemma(dobj)
            words = (dobj.features.get("fold") or "").split()
            from .patterns import qualified_render
            qualified = qualified_render(words, head)
            def _member_fact(collection: str, pol: bool) -> Membership:
                return Membership(
                    provenance=prov, member=member,
                    collection=collection, polarity=pol,
                )

            if any(u.sense() == "preposition" and _bound(u, "anchor") is verb
                   and _bound(u, "object") is dobj for u in reading.units):
                # A PP endpoint is not a predicative class complement. The
                # spatial/temporal relation folds preserve its actual role.
                pass
            elif not polarity and any(
                u.sense() == "preposition" and _bound(u, "anchor") is dobj
                for u in reading.units
            ):
                # Stage 2.2: "Bob is not a student AT YALE" denies the
                # RESTRICTED predicate, and the restriction lives outside the
                # dobj unit where the qualified-compound fix cannot see it —
                # a bare (or compound-qualified) denial would claim more than
                # the sentence said (neg of the restricted phrase licenses no
                # neg of the head). The fold's flat bindings cannot rebuild
                # the full restricted phrase reliably, so it emits NOTHING:
                # decline-safe, and the span-keyed atom layer reads the
                # construction exactly where it is loaded.
                pass
            elif qualified == head:
                facts.append(_member_fact(head, polarity))
            elif polarity:
                facts.append(_member_fact(head, True))
                facts.append(_member_fact(qualified, True))
                # ONE definition of intersectivity, shared with the Atom
                # variant emission (patterns.intersective_split)
                from .patterns import intersective_split

                inter, rest = intersective_split(words, head, reg)
                if inter and rest:
                    facts.append(_member_fact(" ".join(rest + [head]), True))
                for w in inter:
                    facts.append(_member_fact(w, True))
            else:
                facts.append(_member_fact(qualified, False))
        elif (
            dobj is not None
            and dobj.sense() == "value"
            and dobj.features.get("value_kind") == "count"
        ):
            # mining candidate elided-measure-anchors: a bare numeral dobj
            # with NO measure noun stated AT ALL ("who caught 2", "if
            # Kristen has 12") — the generic fold has nowhere to put a
            # noun-less value and would otherwise fall through to the
            # catch-all Predication below (dobj holding the numeral's own
            # surface, e.g. '2' — never usable as an anchor). Emit an
            # explicit UNRESOLVED sentinel fact instead (never a guess);
            # saturate.py's `_anchor_quantity_synth` recovers the measure
            # from the unique measure already in play for this entity, and
            # guards.py's `unresolved-derivation` guard vetoes commit if it
            # never does. Same negated-clause decline as every other
            # Quantity-emitting branch above — a negated bare count must
            # not become a holding at all.
            if not negated_clause:
                facts.append(
                    AnchorQuantity(
                        provenance=prov,
                        entity=_lemma(subject),
                        owner=_owner(subject),
                        qualifier=_qualifier(subject),
                        label=_label(subject),
                        value=float(dobj.features["value"]),
                        verb=verb_lemma,
                        occurrence=occurrence,
                        time=time_label,
                    )
                )
        elif dobj is not None:
            if _is_comparison_object(reading, verb_idx, dobj, reg):
                continue
            if (dobj.features.get("event_singleton") == verb.uid
                    and not any(u.sense() != "punct" for u in reading.units[reading.units.index(dobj)+1:])
                    and not (negated_clause or is_state or prov.modal or prov.distributive)
                    and has_event_polarity and reference_from_unit(subject).resolved
                    and not _has_non_episodic_adverb(reading, verb, reg)):
                facts.append(Quantity(
                    provenance=replace(prov, source="fold:singleton-event", predicate_uid=verb.uid,
                                       footprint=(verb.uid, dobj.features["event_determiner"], dobj.uid)),
                    entity=_lemma(subject), entity_ref=reference_from_unit(subject),
                    owner=_owner(subject), qualifier=_qualifier(subject), label=_label(subject),
                    measure=_lemma(dobj), measure_sub_sense=dobj.sub_sense(),
                    measure_qualifier=_qualifier(dobj), value=1.0, verb=verb_lemma,
                    occurrence=occurrence, time=time_label,
                ))
                continue
            # a quantifier-sensed determiner binding THIS dobj ("has SOME
            # blocks" — 'some' carries a quantifier obligation targeting
            # 'blocks') marks the object as stated-but-unquantified; the
            # anchorless-fold guard (totals._entity_total) reads the flag.
            # Structural only: the ROLE name is checked, never a word —
            # "had to sell boxes" mints the same have-Predication shape
            # with no quantifier anywhere and stays unflagged.
            dobj_idx = reading.units.index(dobj)
            # Possessive-pronoun dobj immediately before an uncounted noun
            # ("Tom sold some of his apples", "Mary stole his apples"): the
            # real affected measure noun is the following noun, not the owner.
            real_dobj = dobj
            if (
                dobj.sense() == "pronoun"
                and reg.word_in_category(dobj.features.get("fold", ""), "possessive_determiner")
                and dobj_idx + 1 < len(reading.units)
                and reading.units[dobj_idx + 1].sense() == "noun"
                and "value" not in reading.units[dobj_idx + 1].features
                and not (
                    dobj_idx >= 2
                    and reg.word_in_category(_lemma(reading.units[dobj_idx - 1]), "partitive")
                    and reading.units[dobj_idx - 2].features.get("value_kind") in ("fraction", "percent", "ratio")
                )
            ):
                real_dobj = reading.units[dobj_idx + 1]
            dobj_fold_head = real_dobj.features.get("fold", "").split()[0] if real_dobj.features.get("fold") else ""
            dobj_unquantified = (
                any(
                    ob.role == "quantifier" and ob.target in (dobj, real_dobj)
                    for u in reading.units
                    for ob in u.features.get("obligations", ())
                )
                or (
                    dobj_idx > 0
                    and reg.word_in_category(_lemma(reading.units[dobj_idx - 1]), "vague_unquantified_determiner")
                    and not any(u.sense() == "ask_cue" for u in reading.units[:dobj_idx])
                )
                or (
                    bool(dobj_fold_head)
                    and dobj_fold_head != _lemma(real_dobj)
                    and reg.word_in_category(dobj_fold_head, "vague_quantity_adjective")
                )
                or (
                    bool(_qualifier(real_dobj))
                    and reg.word_in_category(_qualifier(real_dobj), "vague_quantity_adjective")
                )
                or (
                    reg.word_in_category(verb_lemma, "depletion_phrasal_verb")
                    and any(
                        reg.word_in_category(_lemma(u), "depletion_particle")
                        or (
                            bool(_lemma(u).split())
                            and reg.word_in_category(_lemma(u).split()[0], "depletion_particle")
                        )
                        for u in reading.units[verb_idx + 1:dobj_idx]
                    )
                )
            )
            facts.append(
                Predication(
                    provenance=prov,
                    subject=_lemma(subject),
                    subject_ref=reference_from_unit(subject),
                    verb=verb_lemma,
                    dobj=_lemma(real_dobj),
                    polarity=polarity,
                    dobj_unquantified=dobj_unquantified or bool(real_dobj.features.get("existential_description")),
                    possible_objects=real_dobj.features.get("possible_objects") or None,
                    transfer_recipient=real_dobj.features.get("transfer_recipient"),
                )
            )
            # Comitative counted participant on an uncounted activity object
            # ("Julia played tag with 12 kids", "Tom played chess with 5 friends"):
            # when an affirmative non-state verb takes a bare uncounted activity
            # object followed immediately by 'with <count> <animate>', preserve
            # the counted participant event on the matrix verb.
            if (
                polarity
                and not negated_clause
                and not is_state
                and not prov.modal
                and not prov.distributive
                and not _is_unconsumed_conditional_clause(reading, reg)
                and not _has_non_episodic_adverb(reading, verb, reg)
                and not _has_exclusion_adjunct(reading, reg)
                and not any(
                    u.sense() == "preposition"
                    for u in reading.units[verb_idx + 1:dobj_idx]
                )
                and dobj_idx + 2 < len(reading.units)
            ):
                com_prep = reading.units[dobj_idx + 1]
                com_obj = _bound(com_prep, "object") if com_prep.sense() == "preposition" else None
                if (
                    com_obj is not None
                    and reg.word_in_category(_lemma(com_prep), "accompaniment_preposition")
                    and not reg.word_in_category(_lemma(com_prep), "nonactual_gerund_preposition")
                    and com_obj.features.get("value_kind") == "count"
                    and com_obj.sense() == "noun"
                    and not com_obj.features.get("pattern_consumed")
                    and reg.word_in_category(_lemma(com_obj), "animate")
                    and not _preceded_by_nonexact_modifier(reading, verb, com_obj, reg)
                    and not _followed_by_nonexact_modifier(reading, com_obj, reg)
                ):
                    facts.append(
                        Quantity(
                            provenance=prov,
                            entity=_lemma(subject),
                            entity_ref=reference_from_unit(subject),
                            owner=_owner(subject),
                            qualifier=_qualifier(subject),
                            label=_label(subject),
                            measure=_lemma(com_obj),
                            measure_sub_sense=com_obj.sub_sense(),
                            measure_qualifier=_qualifier(com_obj),
                            value=float(com_obj.features["value"]),
                            verb=verb_lemma,
                            occurrence=occurrence,
                            time=time_label,
                        )
                    )
            # Outbound vague removal / third-party consumption or destruction
            # ("Mary stole some apples from Tom", "Mary stole/ate/ruined his
            # apples", "Someone ate his apples", "A dog ate some of his apples").
            if (
                polarity
                and not negated_clause
                and not is_state
                and (
                    reg.word_in_category(verb_lemma, "passive_removal_verb")
                    or reg.word_in_category(verb_lemma, "source_claim_or_withhold_verb")
                    or reg.word_in_category(verb_lemma, "transfer_in_from_source")
                    or reg.word_in_category(verb_lemma, "acquire")
                    or reg.word_in_category(verb_lemma, "lose")
                    or reg.word_in_category(verb_lemma, "non_loss_damage_verb")
                )
            ):
                src_entity: str | None = None
                src_prep_lemma = ""
                if (src_pair := _transfer_source_complement(reading, verb, real_dobj, reg)) is not None:
                    src_prep, src_obj = src_pair
                    src_prep_lemma = _lemma(src_prep)
                    src_entity = _lemma(src_obj)
                    if src_obj.sense() == "pronoun":
                        ref = _bound(src_obj, "refers")
                        if ref is not None:
                            src_entity = _lemma(ref)
                elif _owner(real_dobj):
                    src_entity = _owner(real_dobj)
                elif (
                    dobj is not real_dobj
                    and dobj.sense() == "pronoun"
                    and (ref := _bound(dobj, "refers")) is not None
                ):
                    src_entity = _lemma(ref)
                if src_entity and src_entity != _lemma(subject):
                    facts.append(
                        VerbalRelation(
                            provenance=prov,
                            entity=src_entity,
                            verb=verb_lemma,
                            prep=src_prep_lemma,
                            obj=_lemma(real_dobj),
                            role="source-holding-contested",
                            polarity=True,
                            event=event_id(reading.sentence_index, verb.uid),
                        )
                    )
            is_bare_plural_scale = (
                (
                    _lemma(dobj) in reg.scales
                    or reg.word_in_category(_lemma(dobj), "plural_vague_scale_noun")
                )
                and (
                    dobj.features.get("number") == "plural"
                    or dobj.surface.lower() != _lemma(dobj)
                )
            )
            if (
                not is_state
                and dobj.sense() == "noun"
                and "value" not in dobj.features
                and (
                    reg.word_in_category(_lemma(dobj), "vague_partitive_quantity_noun")
                    or is_bare_plural_scale
                )
                and (part_content := _partitive_content_unit(reading, dobj, reg)) is not None
                and "value" not in part_content.features
            ):
                facts.append(
                    Predication(
                        provenance=prov,
                        subject=_lemma(subject),
                        subject_ref=reference_from_unit(subject),
                        verb=verb_lemma,
                        dobj=_lemma(part_content),
                        polarity=polarity,
                        dobj_unquantified=True,
                    )
                )
        else:
            pred_attr = ""
            if (
                reg.word_in_category(verb.features.get("fold", ""), "copula")
                or reg.word_in_category(verb_lemma, "inchoative_change_verb")
            ):
                k = verb_idx + 1
                while k < len(reading.units) and reading.units[k].sense() in {"adverb", "negator"}:
                    k += 1
                if (
                    k < len(reading.units)
                    and not _crosses_clause_boundary(reading, verb, reading.units[k])
                    and reading.units[k].sense() == "adjective"
                ):
                    pred_attr = _lemma(reading.units[k])
            # Phrasal total depletion ("He ran out of apples.")
            depl_dobj = None
            depl_unq = False
            if reg.word_in_category(verb_lemma, "depletion_phrasal_verb"):
                k = verb_idx + 1
                if k < len(reading.units):
                    k_lem = _lemma(reading.units[k])
                    if (
                        k + 1 < len(reading.units)
                        and bool(k_lem.split())
                        and len(k_lem.split()) >= 2
                        and reg.word_in_category(k_lem.split()[0], "depletion_particle")
                        and reading.units[k + 1].sense() == "noun"
                    ):
                        depl_dobj = _lemma(reading.units[k + 1])
                        depl_unq = True
                    elif (
                        k + 2 < len(reading.units)
                        and reg.word_in_category(k_lem, "depletion_particle")
                        and reg.word_in_category(_lemma(reading.units[k + 1]), "partitive")
                        and reading.units[k + 2].sense() == "noun"
                    ):
                        depl_dobj = _lemma(reading.units[k + 2])
                        depl_unq = True
            facts.append(
                Predication(
                    provenance=prov,
                    subject=_lemma(subject),
                    subject_ref=reference_from_unit(subject),
                    verb=verb_lemma,
                    dobj=depl_dobj,
                    dobj_unquantified=depl_unq,
                    polarity=polarity,
                    attribute_class=pred_attr,
                )
            )
    if any(isinstance(f, Quantity) and f.segment is not None for f in facts):
        facts.extend(_conjunct_anchors(reading, reg, facts))
    from .monetary import retain_price_currency
    expenses = [
        replace(e, provenance=replace(e.provenance, attribution=purchase_events[e.event]))
        if e.event in purchase_events else e for e in expenses
    ]
    return expenses + [retain_price_currency(f, reading, reg) if isinstance(f, Price) else f for f in facts]


# Public access to the reader’s binding and determination operations.
bound_unit = _bound
has_indefinite_singular_determiner = _has_indefinite_singular_determiner
