"""Sense annotation: lexicon lookup, plural inheritance, name detection.

Definitive dictionaries, never heuristics: a word absent from the lexicon is
marked unknown (a reportable deficiency), never guessed — with two safe
exceptions that are structural, not lexical: capitalized non-initial tokens
read as names, and value-carrying tokens already annotated by numbers.py.
"""

from __future__ import annotations

from ..data.registry import Registry
from .model import Reading

SHARED_NUMBERS = ("singular", "plural")
PUNCT = {".", ",", "!", "?", ";", ":", "–"}


def noun_form_senses(reg: Registry, surface: str, entry, *, inherited: bool = False) -> list[str]:
    """Noun morphology adds a noun reading without inventing other senses.

    An explicit surface entry retains its independent senses. An inherited
    plural gets another sense only when its own category declarations license
    it; a modal or verb on the singular alone is insufficient.
    """
    if inherited:
        tags = reg.word_categories.get(surface, ())
        return ["noun", *(
            sense for sense in entry.senses if sense != "noun"
            and any(reg.root_sense(category) == sense for category in tags)
        )]
    senses = list(entry.senses)
    lemma = reg.plural_to_singular.get(surface)
    nominal = reg.lexicon.get(lemma) if lemma else None
    if nominal is not None and "noun" in nominal.senses and "noun" not in senses:
        senses.append("noun")
    return senses


def _previous_word_unit(reading: Reading, unit) -> object | None:
    prev = None
    for u in reading.units:
        if u is unit:
            return prev
        if u.surface not in PUNCT:
            prev = u
    return prev


def annotate_senses(reading: Reading, reg: Registry) -> Reading:
    for index, unit in enumerate(reading.units):
        fold = unit.features.get("fold", "")
        surface = unit.surface

        if surface in PUNCT:
            reading.record("annotate-sense", unit, {"senses": ["punct"]}, "punctuation")
            continue
        # The `or` is ADDITIVE, not a widening of the shared gate: every other
        # number annotation sets `value` and `value_kind` together, so this
        # cannot pull any pre-existing unit down a new path. A coordinate tuple
        # is the one annotation with a kind but no scalar (numbers.py _TUPLE).
        if "value" in unit.features or unit.features.get("value_kind") in ("tuple", "date", "formula", "range"):
            # a currency amount IS a counted noun ("$5" ≡ "5 dollars"); its
            # measure word comes from the currencies map (data, not code)
            if unit.features.get("currency") and unit.features.get('currency_unit'):
                reading.record(
                    "annotate-sense", unit,
                    {
                        "senses": ["noun"],
                        "lemma": unit.features['currency_unit'],
                        "number": "plural",
                    },
                    f"currency amount {unit.surface!r} reads as a counted "
                    f"{unit.features['currency_unit']!r} noun",
                )
                continue
            kind = unit.features["value_kind"]
            ordinal = reg.attrs.get(fold, {}).get("ordinal_index")
            entry = reg.lexicon.get(fold)
            if (kind == "fraction" and ordinal is not None and entry is not None
                    and "adjective" in entry.senses and index + 1 < len(reading.units)
                    and reg.word_in_category(reading.units[index + 1].features.get("fold", ""), "noun")):
                reading.record("annotate-sense", unit,
                               {"senses": ["adjective"], "lemma": fold,
                                "value": ordinal, "value_kind": "ordinal"},
                               "a declared ordinal immediately modifies a noun")
                continue
            sense = {
                "count": "value", "multiplier": "multiplier", "fraction": "fraction",
                "ordinal": "ordinal",
                # a coordinate tuple ("(3,4)" -> numbers.py's _TUPLE): its own
                # sense, so it is never an unknown word and never a `value` (it
                # carries no scalar and demands no `quantifies` obligation).
                "tuple": "tuple",
                # an ISO date: its own sense for the same reason as a tuple --
                # it carries no scalar and demands no `quantifies` obligation
                "date": "date",
                # a chemical formula: its own sense for the same reason as a
                # tuple or a date — no scalar, no `quantifies` obligation
                "formula": "formula",
                # an en-dash numeric range ("6–11"): non-scalar label, never a
                # count and never an unknown word
                "range": "range",
            }[kind]
            reading.record("annotate-sense", unit, {"senses": [sense]}, f"value token ({kind})")
            continue

        # A noun's number-forms share ONE identity (difg's _noun_lemma): the
        # plural mapping canonicalizes the lemma even when the plural surface
        # has its own lexicon entry.
        entry = reg.lexicon.get(fold)
        number: str | None = "singular"
        shared = fold in reg.shared_number_forms
        singular = fold
        implicit_plural = False
        if fold in reg.plural_to_singular:
            singular = reg.plural_to_singular[fold]
            number = None if shared else "plural"
            if entry is None:
                entry = reg.lexicon.get(singular)
                # A declared plural is morphology for the NOUN sense. If its
                # singular lemma is independently polysemous ("can" is modal
                # + noun, with noun plural "cans"), inheriting every singular
                # sense lets coverage arbitration reinterpret the plural as
                # an impossible inflected modal. A non-noun sense survives
                # only when the PLURAL SURFACE itself has a declarative
                # category rooted at that sense ("costs" is explicitly a
                # price verb as well as the plural noun). An explicit
                # plural-surface lexicon entry remains authoritative too.
                implicit_plural = entry is not None

        # A capitalized mid-sentence word WITHOUT a preceding article is a
        # name even when the lowercase word is known ("Is Rose a teacher?"
        # vs "the rose wilted") — proper nouns don't take articles.
        # EXCEPT a `timeperiod` category word (mining candidate time-
        # period-qualified-events: 'Monday', 'Tuesday', ... — always
        # capitalized by English convention, and never a person's name in
        # this corpus, unlike genuinely name-ambiguous words such as
        # 'Rose'). Without this exemption every weekday adjunct sentence
        # ("On Monday, Sam sold...") misread its weekday as a second bare
        # NAME, which then polluted `_discourse_candidates` (document.py)
        # with a spurious second antecedent and broke cross-sentence
        # pronoun binding for the following sentence's "he"/"she" — not
        # merely a wrong sense for the weekday word itself. Structural
        # (category membership), never a literal word list.
        if (
            entry is not None
            and surface[:1].isupper()
            and surface[1:].islower()
            and unit.words[0].index > 0
            # Capitalization cannot introduce a competing proper-name read
            # when the lexicon gives the surface exactly one, verbal sense.
            # This is the ordinary case-insensitive predicate path for text
            # such as "Aven Receives 10 apples".  Noun/verb polysemes remain
            # name-eligible, as do noun-only words such as "Rose"; only an
            # otherwise unambiguous verb is protected from being merged into
            # its preceding subject as a multiword name.
            and set(entry.senses) != {"verb"}
            and not reg.word_in_category(fold, "timeperiod")
            and not reg.word_in_category(fold, "conventionally_capitalized_modifier")
            and not (reg.word_in_category(fold, "numeric_index_head")
                     and any(next_u.words[0].index == unit.words[-1].index + 1
                             and next_u.features.get("value_kind") == "count"
                             for next_u in reading.units))
            # A common noun immediately followed by a productive single-letter
            # uppercase index label ("Box A", "Jar B") stays nominal so
            # condense.py merges it into a labelled holder rather than turning
            # the head into a proper name mid-sentence.
            and not (
                "noun" in entry.senses
                and any(
                    next_u.words[0].index == unit.words[-1].index + 1
                    and len(next_u.surface) == 1
                    and next_u.surface.isupper()
                    and next_u.surface.isalpha()
                    and (
                        (next_entry := reg.lexicon.get(next_u.features.get("fold"))) is None
                        or "article" in next_entry.senses
                    )
                    for next_u in reading.units
                )
            )
            # a QUANTIFIER's capital is never a naming signal: an embedded
            # clause keeps its sentence-initial capital ("Is it true that No
            # plants are mushrooms?" — the FOLIO wrapper construction), and a
            # name-annotated 'No' binds ground-ask subject slots while the
            # quantifier meaning vanishes. Same structural shape as the
            # timeperiod exemption above; sense reference, never a word list.
            # Measured trade: quantifier-headed REAL names are one item across
            # all seven DEV corpora ('All Goods Available store', declines
            # before and after) vs 78 wrapper-capitalized quantifier
            # conclusions in folio dev-train alone.
            and "quantifier" not in entry.senses
            # ... and neither is an ARTICLE's: the same wrapper construction
            # embeds "The <Title> is ..." with its sentence-initial capital
            # intact, and a name-annotated 'The' pairwise-merges into the
            # title ('the dog of zar') while the premise side — where 'The'
            # IS sentence-initial and stays an article — keys 'dog of zar':
            # the same text stops echoing itself. 'The Hague'-style names
            # survive: the article is skippable on both sides, so both
            # renders key 'hague' symmetrically.
            and "article" not in entry.senses
        ):
            prev = _previous_word_unit(reading, unit)
            prev_fold = prev.features.get("fold") if prev is not None else None
            prev_is_article = (
                reg.lexicon.get(prev_fold) is not None
                and "article" in reg.lexicon[prev_fold].senses
            )
            next_is_title_name = any(
                next_u.words[0].index == unit.words[-1].index + 1
                and next_u.surface[:1].isupper()
                and next_u.surface[1:].islower()
                and not reg.word_in_category(next_u.features.get("fold", ""), "timeperiod")
                for next_u in reading.units
            )
            if not prev_is_article or next_is_title_name:
                reading.record(
                    "annotate-sense", unit,
                    {"senses": ["name"], "lemma": fold, "number": "singular"},
                    "capitalized mid-sentence without article → name",
                )
                continue

        if entry is not None:
            # Explicit name homographs keep the written name as their identity.
            # Only the common-word reading inherits an inflection's lemma.
            if "name" in entry.senses and len(entry.senses) >= 2:
                prev = _previous_word_unit(reading, unit)
                previous = reg.lexicon.get(prev.features.get("fold")) if prev else None
                named = (surface[:1].isupper() and surface[1:].islower()
                         and not (previous and "article" in previous.senses)
                         and number != "plural")
                common_senses = [s for s in entry.senses if s != "name"]
                if named or len(common_senses) == 1:
                    common = common_senses[0]
                    lemma = reg.verb_lemmas.get(fold, fold) if common == "verb" else singular
                    reading.record(
                        "annotate-sense", unit,
                        {"senses": ["name" if named else common],
                         "lemma": fold if named else lemma, "number": "singular" if named else number,
                         **({"number_options": SHARED_NUMBERS}
                            if shared and not named and common == "noun" else {})},
                        "declared name homograph resolved by capitalization and article",
                    )
                    continue
                resolved_senses = [
                    s for s in noun_form_senses(reg, fold, entry, inherited=implicit_plural)
                    if s != "name"
                ]
                lemma = singular if singular != fold and "noun" in resolved_senses else (
                    reg.verb_lemmas.get(fold, fold) if "verb" in resolved_senses else fold
                )
                reading.record(
                    "annotate-sense", unit,
                    {"senses": resolved_senses, "lemma": lemma, "number": number},
                    f"lexicon entry {fold!r}",
                )
                continue
            if entry.number is not None and not implicit_plural and not shared:
                number = entry.number
            changes: dict = {
                "senses": noun_form_senses(reg, fold, entry, inherited=implicit_plural),
                "number": number,
            }
            if shared:
                changes["number_options"] = SHARED_NUMBERS
            elif (fold in reg.superordinate_categories and not entry.plural
                  and reg.word_in_category(fold, "mass_quantity_noun")):
                # A mass superordinate may stand for its counted subtypes.
                # This does not license a singular count noun or inflection.
                changes["mass_aggregate"] = True
                changes["number"] = None
            if singular != fold and "noun" in entry.senses:
                changes["lemma"] = singular
            elif "verb" in entry.senses:
                changes["lemma"] = reg.verb_lemmas.get(fold, fold)
            else:
                changes["lemma"] = singular if singular != fold else fold
            subs = reg.word_sub_senses.get(fold)
            if subs:
                allowed_senses = set(changes["senses"])
                active_subs = [
                    sub
                    for sub in subs
                    if (
                        (sub_def := reg.word_sub_sense_defs.get((fold, sub))) is None
                        or sub_def.base_sense in allowed_senses
                    )
                ]
                if active_subs:
                    changes["sub_senses"] = active_subs
                    if len(active_subs) == 1:
                        changes["sub_sense"] = active_subs[0]
            reading.record("annotate-sense", unit, changes, f"lexicon entry {fold!r}")
            continue

        # A capitalized word that is not sentence-initial reads as a name.
        # Sentence-initial capitals are names only if also absent as a common
        # word — which they are here (no lexicon entry), so treat as name too,
        # but keep the ambiguity note for the trace.
        if surface[:1].isupper() and surface[1:].islower():
            reason = (
                "capitalized mid-sentence → name"
                if unit.words[0].index > 0
                else "sentence-initial capital, not in lexicon → name"
            )
            reading.record(
                "annotate-sense", unit,
                {"senses": ["name"], "lemma": fold, "number": "singular"},
                reason,
            )
            continue

        reading.record("annotate-sense", unit, {"unknown": True, "senses": []},
                       f"{surface!r} is not in the lexicon")
    return reading


def disambiguate_sub_senses(reading: Reading, reg: Registry) -> Reading:
    """Narrow active same-POS lexical sub-senses from morphosyntax, partitives, and verb frames.

    Purely data-driven: consults only declared SubSenseDef countability,
    partitive_measure_compatibility, and verb selectional_roles. Never rejects
    a reading or guesses when rival frames disagree.
    """
    if not reg.word_sub_senses:
        return reading

    def _narrow(unit, kept: list[str], reason: str) -> None:
        current = unit.sub_senses()
        ordered = [s for s in current if s in kept]
        if not ordered or len(ordered) >= len(current):
            return
        changes: dict = {"sub_senses": ordered}
        if len(ordered) == 1:
            changes["sub_sense"] = ordered[0]
        reading.record("select-sub-sense", unit, changes, reason)

    units = reading.units

    # Pass A: morphosyntactic countability (count vs. bare singular mass).
    for index, unit in enumerate(units):
        subs = unit.sub_senses()
        if len(subs) <= 1 or unit.sense() != "noun":
            continue
        lemma = unit.features.get("lemma", unit.features.get("fold", ""))
        defs = {sub: reg.word_sub_sense_defs.get((lemma, sub)) for sub in subs}
        countabilities = {sub: (d.countability if d is not None else None) for sub, d in defs.items()}
        prev = _previous_word_unit(reading, unit)
        prev_fold = prev.features.get("fold", "") if prev is not None else ""
        prev_sense = prev.sense() if prev is not None else None
        prev_indef = prev is not None and reg.word_in_category(prev_fold, "indefinite_article")
        prev_det = (
            prev_sense in {"article", "quantifier", "determiner"}
            or (prev is not None and reg.word_in_category(prev_fold, "possessive_determiner"))
            or (prev is not None and reg.word_in_category(prev_fold, "demonstrative"))
        )
        fold = unit.features.get("fold", "")
        resolved_plural = unit.features.get("number") == "plural" and (
            fold != lemma or "number_options" in unit.features
        )
        is_counted = (
            unit.features.get("value_kind") == "count"
            or resolved_plural
            or prev_indef
        )
        if is_counted:
            non_mass = [s for s in subs if countabilities[s] != "mass"]
            if non_mass and len(non_mass) < len(subs):
                _narrow(unit, non_mass, "count syntax excludes mass-only sub-sense")
        elif (
            not resolved_plural
            and unit.features.get("number") == "singular"
            and unit.features.get("value_kind") != "count"
            and not unit.features.get("owner")
            and not unit.features.get("label")
            and not prev_det
        ):
            mass_subs = [s for s in subs if countabilities[s] == "mass"]
            count_subs = [s for s in subs if countabilities[s] == "count"]
            if mass_subs and count_subs:
                _narrow(unit, mass_subs, "bare singular syntax selects mass sub-sense")

    # Pass B: partitive MEASURE of [article] SUBSTANCE compatibility.
    for index, unit in enumerate(units):
        if unit.sense() != "noun" or index + 2 >= len(units):
            continue
        prep = units[index + 1]
        if not reg.word_in_category(prep.features.get("fold", ""), "partitive"):
            continue
        target_idx = index + 2
        if units[target_idx].sense() == "article" and target_idx + 1 < len(units):
            target_idx += 1
        subst = units[target_idx]
        if subst.sense() != "noun":
            continue
        m_subs = unit.sub_senses()
        s_subs = subst.sub_senses()
        if len(m_subs) <= 1 and len(s_subs) <= 1:
            continue
        m_lemma = unit.features.get("lemma", unit.features.get("fold", ""))
        s_lemma = subst.features.get("lemma", subst.features.get("fold", ""))
        m_opts: list[str | None] = list(m_subs) if m_subs else [None]
        s_opts: list[str | None] = list(s_subs) if s_subs else [None]
        valid = [
            (ms, ss)
            for ms in m_opts
            for ss in s_opts
            if reg.partitive_applies_to(
                m_lemma, s_lemma, measure_sub_sense=ms, substance_sub_sense=ss
            )
        ]
        if not valid:
            continue
        if len(m_subs) > 1:
            kept_m = [ms for ms in m_subs if any(v[0] == ms for v in valid)]
            _narrow(unit, kept_m, f"partitive complement {subst.surface!r} selects measure sub-sense")
        if len(s_subs) > 1:
            kept_s = [ss for ss in s_subs if any(v[1] == ss for v in valid)]
            _narrow(subst, kept_s, f"partitive measure {unit.surface!r} selects substance sub-sense")

    # Pass C: bound verb selectional_roles (actor for subject, theme/amount for object).
    # Prefer default (non-explicit) frames first; fall back to explicit-only frames
    # only when no default frame narrows. Broad frames that accept all active
    # sub-senses do not contradict a more specific narrowing frame.
    for unit in units:
        if unit.sense() != "verb":
            continue
        surface = unit.features.get("fold", unit.surface.casefold())
        lemma = unit.features.get("lemma", surface)
        default_frames = reg.selectional_frames(surface) or (
            reg.selectional_frames(lemma) if lemma != surface else ()
        )
        all_frames = reg.all_selectional_frames(surface) or (
            reg.all_selectional_frames(lemma) if lemma != surface else ()
        )
        if not default_frames and not all_frames:
            continue
        for ob in unit.obligations():
            if not ob.met or ob.target is None or not hasattr(ob.target, "sub_senses"):
                continue
            target = ob.target
            t_subs = target.sub_senses()
            if len(t_subs) <= 1:
                continue
            role_names = ("actor",) if ob.need == "subject" else ("theme", "amount") if ob.need in ("dobj", "object") else ()
            if not role_names:
                continue
            for frame_pool in (default_frames, all_frames):
                narrowed_sets: list[tuple[str, ...]] = []
                for _cat, frame in frame_pool:
                    for rname in role_names:
                        role_cat = frame.get(rname)
                        if role_cat is None:
                            continue
                        matched = reg.unit_matching_sub_senses(target, role_cat, t_subs)
                        if matched and len(matched) < len(t_subs):
                            narrowed_sets.append(matched)
                if narrowed_sets:
                    if len(set(narrowed_sets)) == 1:
                        _narrow(
                            target,
                            list(narrowed_sets[0]),
                            f"verb {unit.surface!r} selectional frame narrows {ob.need} sub-sense",
                        )
                    break

    return reading
