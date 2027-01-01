"""Obligation attachment, sense disambiguation by coverage, and binding.

THE CORE PRINCIPLE: every word's role places a demand on the rest of the
sentence; parsing is the discharge of those demands. An obligation binds iff
exactly one candidate satisfies it (definitive-or-decline); what stays unmet
is the deficiency report. Sense ambiguity is resolved by trying each
assignment on a throwaway copy and keeping the unique best-covering one.
"""

from __future__ import annotations

import copy
import itertools

from ..data.registry import Registry
from . import deixis
from .elapsed_time import elapsed_time, medial_elapsed_time
from .model import Obligation, Reading, Unit

# Which sense classes can satisfy each need. Structural knowledge (what KIND
# of word fills a slot), deliberately small and fixed — the per-word facts
# live in the packs.
NEED_CANDIDATES: dict[str, frozenset[str]] = {
    "collection": frozenset({"noun", "pronoun"}),
    "subject": frozenset({"noun", "name", "pronoun"}),
    "dobj": frozenset({"noun", "name", "pronoun", "value"}),
    "object": frozenset({"noun", "name", "pronoun", "value"}),
    "anchor": frozenset({"noun", "name", "value", "verb"}),
    "quantifies": frozenset({"noun"}),
    "negates": frozenset({"verb"}),
    "standard": frozenset({"noun", "name", "value"}),
    "modifies": frozenset({"noun"}),
    "scales": frozenset({"noun", "value"}),
    # "refers" is deliberately ABSENT: a pronoun's antecedent is bound by the
    # DOCUMENT loop against prior sentences, never within its own sentence
    # (a same-sentence noun is an object, not an antecedent)
    "left": frozenset({"value"}),
    "right": frozenset({"value"}),
}

MAX_AMBIGUOUS_UNITS = 4  # cartesian-trial cap; beyond this, decline as ambiguous


def _unit_sense_class(unit: Unit) -> str | None:
    """The sense class a unit presents as a binding candidate."""
    sense = unit.sense()
    if sense in ("value", "multiplier", "fraction"):
        return "value"
    return sense


_SUBJECT_GAP_SKIP = frozenset({"adverb", "auxiliary", "modal", "punct"})


def _gapped_subject_antecedent(reading: Reading, verb: Unit) -> Unit | None:
    """Subject gapping / conjunction reduction: 'Tom gave 3 apples TO SAM and
    [] BOUGHT 5 apples' — the second coordinated verb has an ELIDED subject, a
    zero anaphor whose antecedent is the subject of the FIRST coordinated verb
    ('gave' -> Tom), never the nearest noun (the recipient 'Sam', which the
    SYNTAX adjacency metric would otherwise pick). This is an anaphoric
    resolution — the same kind the document loop runs for pronouns, scoped here
    to the intra-clausal gap — not a distance arbitration.

    Fires ONLY when `verb` is a BARE conjoined verb: the first non-function token
    to its left is a coordinator ('and' / comma), with NO subject noun of its
    own between them. An explicit second subject ('...and SAM ate') or any other
    shape returns None, so ordinary subject resolution is completely untouched.
    Returns the first verb's already-bound subject (the fixpoint discharges the
    earlier clause's subject first), or None."""
    units = reading.units
    try:
        i = units.index(verb)
    except ValueError:
        return None
    j = i - 1
    while j >= 0 and units[j].sense() in _SUBJECT_GAP_SKIP:
        j -= 1
    if j < 0 or not (units[j].sense() == "conjunction" or units[j].surface == ","):
        return None  # not a bare-conjoined verb — an explicit subject or no coordinator
    k = j - 1
    while k >= 0 and units[k].sense() != "verb":
        k -= 1
    if k < 0:
        return None
    for ob in units[k].obligations():
        if ob.need == "subject" and ob.met and isinstance(ob.target, Unit):
            return ob.target
    return None


def _conjoined_sibling(reading: Reading, unit: Unit, reg: Registry) -> Unit | None:
    """Another participant conjoined to `unit`: '<name> and <name>',
    '<name>, <name>, and <name>', or '<pronoun/name> and <poss/det> <noun>'
    (e.g. 'He and his cousin have ...', 'Tom and his brother have ...').
    Returns any one sibling (non-uniqueness is all the caller needs)."""
    units = reading.units
    try:
        i = units.index(unit)
    except ValueError:
        return None
    # A possessive determiner attached to a following noun ("his sister") is
    # not an independent conjunct; coordination is checked on its head noun.
    if (
        unit.sense() == "pronoun"
        and reg.word_in_category(unit.features.get("fold", ""), "possessive_determiner")
        and any(u.features.get("owner_ref_uid") == unit.uid for u in units)
    ):
        return None

    def _bound_as_earlier_object(cand: Unit, limit: int) -> bool:
        return any(
            (
                v.sense() == "verb"
                and any(ob.need == "dobj" and ob.met and ob.target is cand for ob in v.obligations())
            )
            or (
                v.sense() == "preposition"
                and any(ob.need == "object" and ob.met and ob.target is cand for ob in v.obligations())
            )
            for v in units[:limit]
        )

    def _linked(j: int, step: int) -> Unit | None:
        k = j + step
        # For a leftward scan from an owned/determined noun ("He and his
        # cousin", "Tom and his brother"), step past the single attached
        # possessive determiner or article to inspect the explicit additive
        # coordinator (never a bare comma, which can separate a fronted
        # clause from the main subject).
        skipped_det = False
        if (
            step == -1
            and unit.sense() == "noun"
            and 0 <= k < len(units)
            and (
                unit.features.get("owner_ref_uid") == units[k].uid
                or units[k].sense() == "article"
            )
        ):
            skipped_det = True
            k += step
        # one linker: a conjunction, or a comma directly between names
        if not (0 <= k < len(units)):
            return None
        linker = units[k]
        if (step == 1 and linker.surface == "," and unit.sense() == "noun"
                and reg.word_in_category(unit.features.get("lemma", ""), "duration_measure")
                and i <= reg.elapsed_time_max_units and elapsed_time(units[:i + 1], reg)):
            # The comma ends a complete fronted interval. Its unit cannot be
            # a second subject coordinated with the name after the comma.
            return None
        is_additive_conj = (
            linker.sense() == "conjunction"
            and reg.word_in_category(
                linker.features.get("lemma", linker.features.get("fold", "")),
                "holder_list_conjunction",
            )
        )
        if skipped_det and not is_additive_conj:
            return None
        if linker.sense() == "conjunction" or linker.surface == ",":
            # A common noun already bound as the direct object of a preceding
            # verb ("Tom is a worker and Tom is not a writer") cannot be
            # conjoined as a sibling subject with the next clause's name.
            if step == 1 and unit.sense() != "name" and any(
                v.sense() == "verb"
                and any(ob.need == "dobj" and ob.met and ob.target is unit for ob in v.obligations())
                for v in units[:i]
            ):
                return None
            k += step
            if 0 <= k < len(units):
                nxt = units[k]
                # ", and Donna" — comma followed by conjunction
                if linker.surface == "," and nxt.sense() == "conjunction":
                    k += step
                    nxt = units[k] if 0 <= k < len(units) else None
                if nxt is not None:
                    if skipped_det:
                        # Only a clause-level name or non-possessive pronoun
                        # (not an earlier verb/preposition object) can be the
                        # left conjunct of "<X> and <det> <noun>".
                        is_non_poss_pronoun = (
                            nxt.sense() == "pronoun"
                            and not reg.word_in_category(
                                nxt.features.get("fold", ""),
                                "possessive_determiner",
                            )
                        )
                        if (nxt.sense() == "name" or is_non_poss_pronoun) and not _bound_as_earlier_object(nxt, k):
                            return nxt
                    elif nxt.sense() == "name" and not (
                        linker.surface == "," and (
                            (nxt.sense() == "name" and _bound_as_earlier_object(nxt, k))
                            or (unit.sense() == "name" and _bound_as_earlier_object(unit, i))
                        )
                    ):
                        return nxt
                    elif (
                        step == -1
                        and is_additive_conj
                        and nxt.sense() == "pronoun"
                        and not reg.word_in_category(
                            nxt.features.get("fold", ""),
                            "possessive_determiner",
                        )
                        and not _bound_as_earlier_object(nxt, k)
                    ):
                        return nxt
        return None

    return _linked(i, +1) or _linked(i, -1)


def _crosses_clause_boundary(reading: Reading, a: Unit, b: Unit) -> bool:
    lo, hi = sorted((a.span[0], b.span[0]))
    return any(
        u.sense() == "complementizer" and lo < u.span[0] < hi
        for u in reading.units
    )


def _relative_clause_subject_antecedent(
    reading: Reading, candidate: Unit, holder: Unit, reg: Registry | None = None
) -> bool:
    """Bind a restrictive relative to its adjacent nominal antecedent.

    Counted, article-anchored, possessed and licensed bare mass phrases can
    supply the subject. The marker must immediately follow the antecedent;
    an intervening complementizer blocks access to a nested clause. Ordinary
    subordinate clauses never gain a nominal subject across that boundary.
    Count evidence may be condensed or still carried by a bound numeral.
    """
    if candidate.sense() != "noun":
        return False
    counted = candidate.features.get("value_kind") == "count" or any(
        ob.need == "quantifies" and ob.met and ob.target is candidate
        for unit in reading.units
        for ob in unit.obligations()
    )
    from .patterns import is_referential_entity
    if not counted and not (reg is not None and is_referential_entity(
            reading, candidate, reg, bare_reference_category="mass_quantity_noun")):
        return False
    units = reading.units
    try:
        idx = units.index(candidate)
    except ValueError:
        return False
    if idx + 1 >= len(units):
        return False
    marker = units[idx + 1]
    if marker.sense() != "complementizer":
        return False
    if holder.span[0] <= marker.span[0]:
        return False
    for u in units:
        if u.uid == marker.uid:
            continue
        if u.sense() == "complementizer" and marker.span[0] < u.span[0] < holder.span[0]:
            return False
    return True


def attach_obligations(reading: Reading, reg: Registry) -> Reading:
    for unit in reading.units:
        sense = unit.sense()
        if sense is None:
            continue
        role = reg.role_obligations.get(sense)
        if role is None:
            continue
        indefinite_pronoun = (
            sense == "pronoun"
            and reg.word_in_category(unit.features.get("fold", ""), "indefinite_pronoun")
        )
        u_idx = reading.units.index(unit)
        weather_expletive = (
            sense == "pronoun"
            and reg.word_in_category(unit.features.get("fold", ""), "expletive_pronoun")
            and u_idx + 1 < len(reading.units)
            and reading.units[u_idx + 1].sense() == "verb"
            and reg.word_in_category(
                reading.units[u_idx + 1].features.get("fold", ""), "weather_verb"
            )
        )
        clock_time_value = (
            sense == "value"
            and u_idx + 1 < len(reading.units)
            and reg.word_in_category(
                reading.units[u_idx + 1].features.get("fold", ""), "clock_point_marker"
            )
        )
        raw_val = unit.features.get("value")
        year_after_temporal_start = (
            sense == "value"
            and unit.features.get("value_kind") == "count"
            and isinstance(raw_val, (int, float))
            and 1000 <= raw_val <= 2999
            and raw_val == int(raw_val)
            and u_idx > 0
            and reading.units[u_idx - 1].sense() == "preposition"
            and reg.word_in_category(
                reading.units[u_idx - 1].features.get("fold", ""),
                "temporal_start_preposition",
            )
            and (
                u_idx + 1 == len(reading.units)
                or reading.units[u_idx + 1].sense() != "noun"
            )
        )
        obligations = [
            Obligation(
                role=sense,
                need=need,
                optional=(need in role.optional)
                or ((indefinite_pronoun or weather_expletive) and need == "refers")
                or ((clock_time_value or year_after_temporal_start) and need == "quantifies"),
            )
            for need in role.needs
        ]
        reading.record(
            "attach-obligations", unit,
            {"obligations": obligations},
            f"role {sense!r} demands {role.needs}",
        )
    return reading


def _infinitive_after_object(reading: Reading, verb: Unit, reg: Registry) -> bool:
    """A verb's object can be a resource for a following purpose clause.

    In "needs a brush to clean ..." proximity cannot establish who cleans,
    or that any cleaning took place. Leave control to an explicit construction.
    """
    units = reading.units
    i = units.index(verb) - 1
    while i >= 0 and units[i].sense() in {"adverb", "negator"}:
        i -= 1
    if i < 2 or not reg.word_in_category(units[i].features.get("lemma", ""), "infinitival_marker"):
        return False
    from .patterns import is_bare_verb_form

    if not is_bare_verb_form(verb.features.get("fold", ""), verb.features.get("lemma", "")):
        return False
    # Require the object itself or its attached prepositional complement
    # immediately before the marker. A separate span in "it took Omar
    # five hours to finish" leaves Omar available as the actor.
    head = units[i - 1]
    for governor in reversed(units[:i]):
        if governor.sense() in {"punct", "complementizer"}:
            break
        if governor.sense() == "preposition":
            links = {ob.need: ob.target for ob in governor.obligations()}
            if links.get("object") is head and isinstance(links.get("anchor"), Unit):
                head = links["anchor"]
        if governor.sense() == "verb":
            return any(
                ob.need == "dobj" and ob.target is head
                for ob in governor.obligations()
            )
    return False


def subject_modifier_end(reading: Reading, head: Unit, verb: Unit, reg: Registry) -> int | None:
    """Return the end of a complete modifier inside a subject, if licensed."""
    units = reading.units
    start, stop = units.index(head) + 1, units.index(verb)
    if stop <= start or head.sense() != "noun":
        return None
    link = units[start]
    if link.sense() == "preposition":
        if not any(o.need == "anchor" and o.target is head for o in link.obligations()):
            return None
        obj = next((o.target for o in link.obligations() if o.need == "object"), None)
        if not isinstance(obj, Unit) or obj not in units[start + 1:stop]:
            return None
        end = units.index(obj) + 1
        if any(u.sense() not in {"article", "adjective"} for u in units[start + 1:end - 1]):
            return None
    elif link.sense() == "complementizer" and start + 1 < stop:
        relative = units[start + 1]
        if (relative.sense() != "verb"
                or not _relative_clause_subject_antecedent(reading, head, relative, reg)
                or not any(o.need == "subject" and o.target is head for o in relative.obligations())):
            return None
        end = start + 2
    else:
        return None
    return end if all(u.sense() in {"adverb", "auxiliary", "modal"} for u in units[end:stop]) else None


def _candidates(reading: Reading, holder: Unit, ob: Obligation, reg: Registry) -> list[Unit]:
    wanted = NEED_CANDIDATES.get(ob.need, frozenset())
    role = reg.role_obligations.get(ob.role)
    direction = role.direction.get(ob.need, "either") if role else "either"

    # A prepositional total is complete without an additional nominal object.
    if (ob.need == "object" and ob.role == "preposition"
            and reg.unit_in_category(holder, "group_total_preposition")):
        following = reading.units[reading.units.index(holder)+1:]
        if (following and following[0].sense() == "aggregate"
                and reg.unit_in_category(following[0], "prepositional_group_total_marker")):
            return [following[0]]

    if ob.need == "object" and ob.role == "preposition" and any(
        reg.word_in_category(holder.features.get("fold", ""), category)
        for category in ("temporal_before_preposition", "temporal_after_preposition")
    ):
        following = reading.units[reading.units.index(holder)+1:]
        if following and following[0].sense() == "time" and reg.word_in_category(
            following[0].features.get("fold", ""), "day_deictic_marker"
        ):
            return [following[0]]

    # Do-support and modal negation ("does not have", "did not buy", "will
    # not give"): when an auxiliary or modal stands immediately to the left
    # of the negator (crossing only adverbs), `not` scopes the immediately
    # following main verb to its right rather than searching left across an
    # earlier clause. Copular negation ("is not") has a verb on the left and
    # retains the ordinary leftward scan below.
    if ob.need == "negates":
        idx = reading.units.index(holder)
        left_idx = idx - 1
        while left_idx >= 0 and reading.units[left_idx].sense() == "adverb":
            left_idx -= 1
        if left_idx >= 0 and reading.units[left_idx].sense() in ("auxiliary", "modal"):
            right_idx = idx + 1
            while right_idx < len(reading.units) and reading.units[right_idx].sense() == "adverb":
                right_idx += 1
            if right_idx < len(reading.units) and reading.units[right_idx].sense() == "verb":
                return [reading.units[right_idx]]

    # `quantifies` is strictly LOCAL: a count quantifies the noun it can
    # reach crossing only nominal material (articles, adjectives, punct-free
    # nouns), or a single additive marker ("5 more apples") when no
    # comparative standard marker ("than"/"as") follows the noun. Any other
    # sense in between ("5 LESS THAN half as many coconut trees") means the
    # value does NOT count that noun — leave it unmet and let the
    # deficiency/guard machinery decline, never mis-bind.
    if ob.need == "quantifies":
        idx = reading.units.index(holder)
        crossed_additive = False
        for offset, unit in enumerate(reading.units[idx + 1 :], start=idx + 1):
            sense = unit.sense()
            if sense in ("article", "adjective"):
                continue
            if (
                not crossed_additive
                and sense == "comparative"
                and reg.word_in_category(
                    unit.features.get("lemma", unit.features.get("fold", "")),
                    "batch_additional_marker",
                )
            ):
                # Additive quantification ("got 5 more apples") applies only to
                # non-state event verbs; state verbs ("All hands have 16 more
                # drinks") without "than" are elided comparatives, not additive
                # events.
                prev_verb = next(
                    (
                        u for u in reversed(reading.units[:idx])
                        if u.sense() == "verb"
                    ),
                    None,
                )
                if prev_verb is not None and reg.word_in_category(
                    prev_verb.features.get("lemma", prev_verb.features.get("fold", "")),
                    "state",
                ):
                    return []
                crossed_additive = True
                continue
            if sense == "noun":
                if crossed_additive:
                    # Reject additive quantification if a comparative standard
                    # marker ("than"/"as") appears later in the same clause
                    # ("4 more items on the trail than Clara").
                    for tail in reading.units[offset + 1 :]:
                        t_sense = tail.sense()
                        if t_sense in ("verb", "conjunction", "complementizer") or tail.surface in (".", "?", "!", ";"):
                            break
                        if t_sense == "particle":
                            t_lemma = tail.features.get("lemma", tail.features.get("fold", ""))
                            if reg.word_in_category(t_lemma, "relational_marker") or reg.word_in_category(
                                t_lemma, "equative_marker"
                            ):
                                return []
                return [unit]
            return []
        return []
    out = []
    for unit in reading.units:
        if unit.uid == holder.uid:
            continue
        if _unit_sense_class(unit) not in wanted:
            continue
        if direction == "left" and unit.span[0] > holder.span[0]:
            continue
        if direction == "right" and unit.span[0] < holder.span[0]:
            continue
        # arguments are CLAUSE-LOCAL: a complementizer ("found out THAT
        # 7 caps weigh…") is a boundary no subject/dobj binding may cross
        # — EXCEPT a restrictive 'that'-relative clause's verb may still
        # reach its own antecedent for its subject (see
        # _relative_clause_subject_antecedent; mining candidate
        # that-relative-clause-binding).
        if ob.need in ("subject", "dobj", "object") and _crosses_clause_boundary(
            reading, holder, unit
        ):
            if not (
                ob.need == "subject"
                and _relative_clause_subject_antecedent(reading, unit, holder, reg)
            ):
                continue
        # A verb cannot steal a direct object across a coordinated verbal
        # conjunct ("Mary smiled and took 3 apples from Tom.").
        if ob.need == "dobj" and holder.sense() == "verb":
            seen_conj = False
            crossed_coord_verb = False
            for mid in reading.units:
                if holder.span[0] < mid.span[0] < unit.span[0]:
                    if mid.sense() == "conjunction":
                        seen_conj = True
                    elif seen_conj and mid.sense() == "verb":
                        crossed_coord_verb = True
                        break
            if crossed_coord_verb:
                continue
        out.append(unit)
    # A bare value competes for an argument slot only when nothing nominal
    # does ("Tom ate 3" is elliptical; "Tom ate 3 apples" condensed anyway).
    if ob.need in ("dobj", "object", "standard"):
        nominal = [u for u in out if _unit_sense_class(u) != "value"]
        if nominal:
            out = nominal
    # A counted noun is rarely an AGENT: "he made $100,000 and got a bonus"
    # must not give 'got' the subject '$100,000'. Prefer uncounted nominals.
    # This must run BEFORE the conjoined-sibling check below: a counted
    # noun sitting immediately before "and <Name>" ("...scored 4 goals AND
    # Michael scored...") is itself a (wrong) subject candidate for the
    # SECOND clause's verb, and if left in `out` its adjacency to the
    # coordinator makes the sibling check below misread the new clause's
    # subject as a conjunct of the counted noun — silently dropping the
    # second clause's subject entirely (mining candidate
    # coordinated-clause-conjuncts). Filtering counted nouns out of `out`
    # first ensures the sibling check only ever considers genuine nominal
    # subject candidates.
    if ob.need == "subject":
        # A fully attached nominal modifier cannot donate its object as
        # matrix subject. Leave coordination and fractional subjects alone.
        if holder.sense() == "verb" and len(out) > 1:
            head = out[0]
            if (head.sense() == "noun"
                    and all(u.sense() in {"article", "adjective"}
                            for u in reading.units[:reading.units.index(head)])
                    and subject_modifier_end(reading, head, holder, reg) is not None):
                return [head]
        if len(out) > 1 and any(reg.word_in_category(u.features.get("lemma", ""), "duration_measure")
                                for u in out):
            # A noun inside a complete medial time adjunct cannot own the
            # following predicate. Keep every other subject candidate in play.
            end = reading.units.index(holder)
            for candidate in out:
                start = reading.units.index(candidate) + 1
                if start < end and end - start <= reg.elapsed_time_max_units + 2:
                    between = reading.units[start:end]
                    if medial_elapsed_time(between, reg):
                        out = [u for u in out if u not in between]
                        break
        uncounted = [u for u in out if u.features.get("value_kind") != "count"]
        if uncounted:
            out = uncounted
        # Exclude fronted prepositional-adjunct objects separated from the main
        # verb by a comma ("Unlike Tom, Mary has 7 apples.", "Besides Tom, Mary
        # visited the park.") so the PP object never competes for verb.subject.
        def _is_fronted_pp_object(cand: Unit) -> bool:
            if cand.sense() != "name":
                if cand.sense() not in ("noun", "pronoun"):
                    return False
                if reg.word_in_category(cand.features.get("lemma", ""), "timeperiod"):
                    return False
            if not any(
                u.surface == "," and cand.span[1] <= u.span[0] and u.span[1] <= holder.span[0]
                for u in reading.units
            ):
                return False
            return any(
                p.sense() == "preposition"
                and p.span[1] <= cand.span[0]
                and any(o.need == "object" and o.met and o.target is cand for o in p.obligations())
                for p in reading.units
            )
        non_fronted_pp = [u for u in out if not _is_fronted_pp_object(u)]
        if non_fronted_pp:
            out = non_fronted_pp
    # Subject gapping: a bare conjoined verb inherits the FIRST clause's subject
    # anaphorically, overriding the nearest-noun adjustment below (which would
    # mis-attribute it to the first clause's object). Tightly scoped — see
    # `_gapped_subject_antecedent` — so no ordinary subject is affected.
    if ob.need == "subject":
        antecedent = _gapped_subject_antecedent(reading, holder)
        if antecedent is not None:
            # Authoritative: the anaphoric antecedent OVERRIDES the distance
            # window that otherwise scoped `out` to the nearest clause (which is
            # exactly why the first clause's subject was out of reach). The
            # fixpoint in bind() discharges the earlier clause's subject before
            # this one, so the antecedent is already resolved when this fires.
            return [antecedent]
    if ob.need == "subject" and not out:
        # Standalone demonstrative determiner immediately preceding a verb
        # ("This is a good book", "These are good books", "Those cost $5").
        idx = reading.units.index(holder) - 1
        while idx >= 0 and reading.units[idx].sense() == "adverb":
            idx -= 1
        if (
            idx >= 0
            and reading.units[idx].senses() == ["article"]
            and (idx == 0 or reading.units[idx - 1].sense() != "preposition")
            and reg.word_in_category(
                reading.units[idx].features.get("fold", ""),
                "demonstrative_determiner",
            )
        ):
            return [reading.units[idx]]
    # A conjoined name ("Frankie AND Carla played…") is not a lone subject —
    # the subject is the GROUP. Keep both conjuncts in play and FORBID
    # adjacency from arbitrating between them: the binding stays non-unique
    # (unmet) rather than attributing the fact to the nearer name.
    if ob.need == "subject":
        for candidate in list(out):
            sibling = _conjoined_sibling(reading, candidate, reg)
            if sibling is not None:
                if sibling not in out:
                    out.append(sibling)
                return out
    if len(out) > 1:
        # Adjacency arbitration: the nearest candidate wins ONLY if strictly nearer than
        # all others; equal distance stays ambiguous.
        #
        # THE ONE SITE IN THE TREE THAT ALREADY RANKED. deixis.resolve was generalised
        # FROM this code, so migrating it uses the REAL metric (token_distance from the
        # holder's span) rather than `constant` — and is still 0-diff, because the
        # hand-written sort-then-strictly-dominate below is byte-for-byte what resolve
        # does. This is the only migration in phase 6 where the origo is a genuine
        # POSITION rather than an empty placeholder.
        #
        # journal is deliberately NOT threaded here. `_candidates` runs inside
        # `disambiguate`'s deepcopied TRIAL readings (up to |senses|^4 of them), and a
        # trial's candidate set reflects a sense assignment that was REJECTED —
        # recording it would render a discarded hypothesis as a real resolution. No log
        # reaches this far anyway, so `journal=None` falls out for free; journaling it
        # would need an explicit trial guard first.
        winner = deixis.resolve(
            [
                deixis.Referent(
                    dimension=deixis.SYNTAX,
                    key=unit.uid,
                    payload=unit,
                    sentence=reading.sentence_index,
                    span=unit.span,
                )
                for unit in out
            ],
            deixis.Origo(sentence=reading.sentence_index, span=holder.span),
            deixis.token_distance,
            dimension=deixis.SYNTAX,
        )
        if winner is not None:
            return [winner.payload]
    return out


def bind(reading: Reading, reg: Registry) -> Reading:
    """Discharge obligations where exactly one candidate fits. Iterates to a
    fixpoint: a binding can disambiguate a later one."""
    changed = True
    while changed:
        changed = False
        for unit in reading.units:
            obligations = unit.obligations()
            for i, ob in enumerate(obligations):
                if ob.met:
                    continue
                if ob.need == "subject" and ob.role == "verb" and _infinitive_after_object(reading, unit, reg):
                    # This infinitive takes no overt subject. Keep the slot
                    # available for a rule that explicitly binds its actor.
                    if not ob.optional:
                        new = list(obligations)
                        new[i] = Obligation(ob.role, ob.need, optional=True)
                        reading.record(
                            "implicit-subject", unit, {"obligations": new},
                            f"{unit.surface!r} is an infinitive following an object",
                        )
                        obligations = new
                    continue
                found = _candidates(reading, unit, ob, reg)
                if len(found) == 1:
                    new = list(obligations)
                    new[i] = Obligation(ob.role, ob.need, target=found[0], optional=ob.optional)
                    reading.record(
                        "bind", unit,
                        {"obligations": new},
                        f"{unit.surface!r}.{ob.need} -> {found[0].surface!r} (unique candidate)",
                    )
                    # Preserve earlier links on this unit when filling its
                    # next slot. Both ends of a modifier must be visible
                    # before the following predicate chooses a subject.
                    obligations = new
                    changed = True
    return reading


def _coverage_score(reading: Reading, reg: Registry) -> tuple[int, int]:
    """(unmet non-optional obligations, disconnected units) — lower is better.

    A unit is DISCONNECTED when it neither serves as any binding's target nor
    discharges an obligation of its own: it contributes nothing to the parse.
    Auxiliaries and modals are exempt — they are function words licensed by
    the verb complex / ask cues ('does Tom read', 'he CAN read'), not content
    words competing for argument slots; penalizing them made arbitration
    prefer a content sense ('can' the noun) that steals a verb's subject from
    the pronoun the sentence actually integrates."""
    trial = copy.deepcopy(reading)
    attach_obligations(trial, reg)
    bind(trial, reg)
    unmet = sum(len(u.unmet()) for u in trial.units)
    bound_targets = {
        ob.target.uid
        for u in trial.units
        for ob in u.obligations()
        if ob.met and isinstance(ob.target, Unit)
    }
    disconnected = sum(
        1
        for u in trial.units
        if u.sense() not in (None, "punct", "auxiliary", "modal")
        and u.uid not in bound_targets
        and not any(ob.met for ob in u.obligations())
    )
    return (unmet, disconnected)


def _relative_marker_licenses_finite_verb(reading: Reading, unit: Unit, reg: Registry | None = None) -> bool:
    """An adjacent nominal relative antecedent supplies the finite subject.

    Do not prefer an inflected noun homograph in ``a coat that costs ...`` or
    ``each of which holds ...``. A subordinate clause with its own subject
    does not have this adjacency.
    """
    from .patterns import is_finite_verb_form

    index = reading.units.index(unit)
    if index < 2:
        return False
    marker, antecedent = reading.units[index - 1], reading.units[index - 2]
    if (
        reg is not None
        and index >= 3
        and marker.sense() == "quantifier"
        and reg.word_in_category(marker.features.get("fold", ""), "partitive_distributive_quantifier")
    ):
        marker, antecedent = reading.units[index - 2], reading.units[index - 3]
    if not is_finite_verb_form(
        unit.features.get("fold", ""), unit.features.get("lemma", ""), reg
    ):
        return False
    if marker.sense() == "wh_which" and (
        antecedent.sense() == "preposition" or antecedent.surface == ","
    ):
        if (
            index + 1 < len(reading.units)
            and reading.units[index + 1].sense() in ("auxiliary", "modal")
        ):
            return False
        return True
    if marker.sense() == "interrogative" and antecedent.sense() in ("noun", "name"):
        return True
    return marker.sense() == "complementizer" and (
        antecedent.sense() == "noun"
        or (reg is not None and _nominal_position_licenses_noun(reading, antecedent, reg))
    )


def _eff_sense(unit: Unit, resolved: dict[int, str] | None = None) -> str | None:
    if resolved is not None:
        s = resolved.get(unit.uid)
        if s is not None:
            return s
    return unit.sense()


def _article_licenses_noun(
    reading: Reading,
    unit: Unit,
    reg: Registry | None = None,
    resolved: dict[int, str] | None = None,
) -> bool:
    """An article to the left, across licensed modifiers, DETERMINES
    this unit: 'A can…'/'the can…' is a nominal, never an auxiliary or modal.
    Pure grammatical skeleton — articles introduce noun phrases; no auxiliary
    or modal can head one."""
    idx = reading.units.index(unit)
    next_u = reading.units[idx + 1] if idx + 1 < len(reading.units) else None
    crossed_modifier = False
    crossed_comparative = False
    crossed_compound_noun = False
    is_monetary_head = (
        reg is not None
        and reg.word_in_category(unit.features.get("lemma", ""), "monetary_amount_head")
    )
    can_compound_head = (
        reg is not None
        and set(unit.senses()) == {"noun", "verb"}
        and not unit.features.get("fold", "").endswith("ing")
        and not (
            (
                next_u is None
                or (
                    _eff_sense(next_u, resolved) in ("punct", "preposition", "adverb")
                    and "verb" not in next_u.senses()
                )
            )
            and any(
                _eff_sense(u, resolved) in ("auxiliary", "modal")
                or "modal" in u.senses()
                or "auxiliary" in u.senses()
                for u in reading.units[:idx]
            )
            and not any(
                (u.sense() == "verb" or (resolved is not None and resolved.get(u.uid) == "verb"))
                for u in reading.units[:idx]
            )
        )
    )
    for offset, prev in enumerate(reversed(reading.units[:idx]), start=1):
        prev_idx = idx - offset
        sense = _eff_sense(prev, resolved)
        nominal_modifier = (
            reg is not None and "noun" in prev.senses()
            and prev.features.get("number") != "plural"
            and reg.attribute_applies_to(
                reg.plural_to_singular.get(prev.features.get("fold", ""), prev.features.get("fold", "")),
                reg.plural_to_singular.get(unit.features.get("fold", ""), unit.features.get("fold", "")),
            )
        )
        prev_lemma = prev.features.get("lemma", prev.features.get("fold", ""))
        is_measure_unit = reg is not None and (
            reg.word_in_category(prev_lemma, "currency_unit")
            or any(reg.word_in_category(prev_lemma, d) for d in reg.dimension_categories)
        )
        if (is_monetary_head and prev.features.get("value_kind") == "count"
                and (
                    reg.word_in_category(prev_lemma, "currency_measure")
                    or reg.word_in_category(prev_lemma, "currency_unit")
                )):
            # A declared monetary head can retain its amount modifier while
            # seeking the article/possessive that licenses this nominal use.
            crossed_modifier = True
            continue
        if (
            sense == "noun"
            and is_measure_unit
            and (
                prev.features.get("number") != "plural"
                or any(reg.word_in_category(prev_lemma, d) for d in reg.dimension_categories)
            )
            and prev_idx > 0
            and reading.units[prev_idx - 1].sense() == "value"
            and reading.units[prev_idx - 1].features.get("value_kind") == "count"
        ):
            # Before count condensation merges `<count> <unit>` ('A 3 kg
            # object', 'a 10 dollar fine'), walk past the unit and its count.
            crossed_modifier = True
            continue
        if (
            sense == "value"
            and prev.features.get("value_kind") == "count"
            and prev_idx + 1 < idx
            and reading.units[prev_idx + 1].sense() == "noun"
            and reg is not None
            and (
                (
                    reading.units[prev_idx + 1].features.get("number") != "plural"
                    and reg.word_in_category(reading.units[prev_idx + 1].features.get("lemma", ""), "currency_unit")
                )
                or any(
                    reg.word_in_category(reading.units[prev_idx + 1].features.get("lemma", ""), d)
                    for d in reg.dimension_categories
                )
            )
        ):
            crossed_modifier = True
            continue
        if (
            sense == "comparative"
            and not (
                reg is not None
                and reg.word_in_category(prev.features.get("fold", ""), "quantity_delta")
            )
        ):
            crossed_modifier = True
            crossed_comparative = True
            continue
        if (
            sense in {"adjective", "ordinal", "fraction"}
            or (
                reg is not None
                and reg.word_in_category(prev.features.get("fold", ""), "prenominal_group_total_marker")
            )
            or (
                reg is not None and "adjective" in prev.senses()
                and (
                    reg.attribute_applies_to(
                        prev.features.get("lemma", prev.features.get("fold", "")),
                        unit.features.get("lemma", unit.features.get("fold", "")),
                    )
                    or reg.word_in_category(prev.features.get("fold", ""), "manner_timing_adverb")
                )
            )
            or nominal_modifier
        ):
            crossed_modifier = True
            continue
        if (
            can_compound_head
            and "noun" in prev.senses()
            and prev.features.get("value_kind") != "count"
        ):
            # Allow walking across unverified compound noun modifiers ("at the
            # home goods store", "the jewelry box is", "opened the jewelry box")
            # only when structurally proved nominal at the determiner below.
            crossed_compound_noun = True
            continue
        # A bare quantifier can itself be a subject ("toys that each cost
        # ..."). Only its explicit adjective makes this a determined noun
        # phrase; do not turn the following finite predicate into a noun.
        # A possessive following an adposition heads its nominal object,
        # even when the head is also a verb ("from her budget"). This does
        # not force object-pronoun + verb complements such as "saw her dress".
        previous_index = reading.units.index(prev)
        prev_fold = prev.features.get("fold", "")

        def _compound_head_proved() -> bool:
            if not crossed_compound_noun:
                return True
            assert reg is not None
            if next_u is not None and next_u.sense() in ("verb", "auxiliary", "modal"):
                return True
            if (
                next_u is not None
                and "verb" in next_u.senses()
                and idx + 2 < len(reading.units)
                and (unit_entry := reg.lexicon.get(unit.features.get("fold", ""))) is not None
                and unit_entry.number_for_sense("verb") == "singular"
                and (next_entry := reg.lexicon.get(next_u.features.get("fold", ""))) is not None
                and next_entry.number_for_sense("verb") != "singular"
                and (
                    reading.units[idx + 2].sense() in ("value", "article")
                    or "value" in reading.units[idx + 2].features
                    or reg.word_in_category(
                        reading.units[idx + 2].features.get("fold", ""),
                        "possessive_determiner",
                    )
                )
            ):
                return True
            if (
                previous_index > 0
                and _eff_sense(reading.units[previous_index - 1], resolved) == "preposition"
                and not reg.word_in_category(
                    reading.units[previous_index - 1].features.get("fold", ""),
                    "partitive",
                )
            ):
                return True
            if (
                (next_u is None or _eff_sense(next_u, resolved) in ("punct", "preposition", "conjunction"))
                and reading.units[idx - 1].features.get("number") != "plural"
                and (entry := reg.lexicon.get(unit.features.get("fold", ""))) is not None
                and entry.number_for_sense("verb") == "plural"
                and not (
                    previous_index > 0
                    and "verb" in reading.units[previous_index - 1].senses()
                    and (
                        reg.word_in_category(
                            reading.units[previous_index - 1].features.get("lemma", ""),
                            "bare_infinitive_governor",
                        )
                        or reg.word_in_category(
                            reading.units[previous_index - 1].features.get("lemma", ""),
                            "perception_causative_verb",
                        )
                        or (
                            reg.word_in_category(
                                reading.units[previous_index - 1].features.get("lemma", ""),
                                "possession_state",
                            )
                            and (
                                reg.word_in_category(
                                    reading.units[idx - 1].features.get("lemma", ""),
                                    "animate",
                                )
                                or (next_u is not None and _eff_sense(next_u, resolved) == "conjunction")
                            )
                        )
                    )
                )
            ):
                return True
            return False

        if sense == "possessive":
            unit_fold = unit.features.get("fold", "")
            unit_entry = reg.lexicon.get(unit_fold) if reg is not None else None
            is_verbal_participle = (
                "verb" in unit.senses()
                and (
                    unit_fold.endswith("ing")
                    or bool(unit_entry and unit_entry.verb and unit_entry.verb.past_participle)
                )
            )
            if is_verbal_participle:
                return False
            # Leave `<owner> 's <responsibility_role> to ...` unmerged for the
            # explicit construction that disambiguates the clitic.
            if (
                reg is not None
                and reg.word_in_category(unit.features.get("lemma", unit_fold), "responsibility_role")
                and next_u is not None
                and reg.word_in_category(next_u.features.get("lemma", ""), "infinitival_marker")
            ):
                return False
            return _compound_head_proved()

        if (
            reg is not None
            and prev.sense() == "pronoun"
            and reg.word_in_category(prev_fold, "determiner_relative_pronoun")
        ):
            return _compound_head_proved()
        if (reg is not None
                and reg.word_in_category(prev_fold, "possessive_determiner")
                and (
                    (
                        not reg.word_in_category(prev_fold, "animate_object_pronoun")
                    )
                    or unit.features.get("fold", "") in reg.plural_to_singular
                    or previous_index == 0
                    or _eff_sense(reading.units[previous_index - 1], resolved) in (
                        "preposition", "conjunction", "time", "punct", "auxiliary", "modal"
                    )
                    or (
                        previous_index > 0
                        and _eff_sense(reading.units[previous_index - 1], resolved) == "verb"
                        and not reg.word_in_category(
                            reading.units[previous_index - 1].features.get("lemma", ""),
                            "bare_infinitive_governor",
                        )
                        and not reg.word_in_category(
                            reading.units[previous_index - 1].features.get("lemma", ""),
                            "perception_causative_verb",
                        )
                        and not (
                            reg.word_in_category(
                                reading.units[previous_index - 1].features.get("lemma", ""),
                                "object_control_nonactual_verb",
                            )
                            and not reg.word_in_category(
                                reading.units[previous_index - 1].features.get("lemma", ""),
                                "purchase",
                            )
                        )
                    )
                )):
            return _compound_head_proved()
        if sense == "article":
            return _compound_head_proved()
        return (
            reg is not None
            and sense == "quantifier"
            and crossed_modifier
            and not crossed_comparative
            and not crossed_compound_noun
        )
    return False


def _counted_compound_licenses_noun(
    reading: Reading,
    unit: Unit,
    reg: Registry,
    resolved: dict[int, str] | None = None,
) -> bool:
    """A counted nominal compound cannot use its modifier as a finite verb.

    Select only an existing noun sense, with an unambiguous following noun
    and an explicit count or comparison boundary on the left. This does not
    change ordinary subject/verb sequences or invent lexical senses.
    """
    index = reading.units.index(unit)
    if index == 0:
        return False
    previous = reading.units[index - 1]
    # Indefinite/definite measured compound head ("a 200 calorie snack",
    # "a 200 calorie treat", "a 200 calorie slice", "a 10 dollar drink"):
    # `<article> <count> <singular-noun>` cannot govern a bare/plural verb.
    if (
        "verb" in unit.senses()
        and index >= 3
        and previous.sense() == "noun"
        and previous.features.get("number") != "plural"
        and not previous.features.get("joined_left_by_hyphen")
        and previous.words[0].before != "-"
        and reading.units[index - 2].sense() == "value"
        and reading.units[index - 2].features.get("value_kind") == "count"
        and reading.units[index - 3].sense() == "article"
        and not unit.features.get("fold", "").endswith("ing")
        and (entry := reg.lexicon.get(unit.features.get("fold", ""))) is not None
        and entry.number_for_sense("verb") == "plural"
        and (
            index + 1 >= len(reading.units)
            or _eff_sense(reading.units[index + 1], resolved)
            in ("punct", "conjunction", "preposition", "verb", "auxiliary", "modal")
        )
    ):
        return True
    # Clause-initial conditional adjective ("Absent rain, Tom buys 5 apples.")
    # takes a nominal complement before the comma, not a bare finite verb.
    if (
        index == 1
        and previous.sense() == "adjective"
        and reg.word_in_category(previous.features.get("fold", ""), "conditional_adjective")
        and index + 1 < len(reading.units)
        and reading.units[index + 1].surface == ","
    ):
        return True
    if (
        previous.sense() == "noun"
        and reg.word_in_category(previous.features.get("lemma", previous.features.get("fold", "")), "percent_word")
        and reg.word_in_category(
            reg.plural_to_singular.get(unit.features.get("fold", ""), unit.features.get("fold", "")),
            "change_direction",
        )
    ):
        return True
    if index + 1 >= len(reading.units):
        return False
    next_u = reading.units[index + 1]
    next_fold = next_u.features.get("fold", "")
    next_entry = reg.lexicon.get(next_fold)
    next_is_plural_nv_head = (
        set(next_u.senses()) == {"noun", "verb"}
        and next_fold in reg.plural_to_singular
        and next_entry is not None
        and next_entry.number_for_sense("verb") == "singular"
    )
    next_is_plain_noun = next_u.senses() == ["noun"]
    if not next_is_plain_noun and not next_is_plural_nv_head:
        return False
    if previous.sense() == "value":
        if next_is_plain_noun or previous.features.get("value") != 1:
            return True
    # Inside a prepositional phrase or plural count phrase, a singular noun
    # modifier followed by a bare/plural verb homograph and an unambiguous
    # head noun ("for peanut butter cookies", "435 chocolate chip cookies")
    # cannot be a subject + finite verb.
    if (
        next_is_plain_noun
        and previous.sense() == "noun"
        and previous.features.get("number") != "plural"
        and index >= 2
        and (
            _eff_sense(reading.units[index - 2], resolved) == "preposition"
            or (
                reading.units[index - 2].sense() == "value"
                and reading.units[index - 2].features.get("value_kind") == "count"
            )
        )
        and (entry := reg.lexicon.get(unit.features.get("fold", ""))) is not None
        and entry.number_for_sense("verb") == "plural"
    ):
        return True
    # In a comparison of classes the head noun is repeated on both
    # sides of the particle. A compatible modifier can be homographic
    # with a finite verb. Require the parallel nominal heads.
    if next_is_plain_noun and previous.sense() == "particle" and index >= 3:
        left, right = reading.units[index - 2], reading.units[index + 1]
        head = right.features.get("fold", "")
        if (left.sense() == "noun"
                and left.features.get("fold") == head
                and reg.attribute_applies_to(unit.features.get("fold", ""),
                                             reg.plural_to_singular.get(head, head))):
            return True
    word = previous.features.get("fold", "")
    if reg.word_in_category(word, "relational_marker"):
        if next_is_plain_noun:
            return True
        if next_is_plural_nv_head and any(
            u.features.get("fold", "") == next_fold and "noun" in u.senses()
            for u in reading.units[:index - 1]
        ):
            return True
    return (
        reg.word_in_category(word, "quantity_delta")
        and index >= 2
        and reading.units[index - 2].sense() == "value"
        and (next_is_plain_noun or reading.units[index - 2].features.get("value") != 1)
    )


def _compatible_modifier_licenses_noun(reading: Reading, unit: Unit, reg: Registry) -> bool:
    """An adjacent, declared adjective selects its compatible nominal head.

    A declared modifier/head pair must license the adjective sense. This
    is the inverse of adjective/head compatibility below, including cases
    where both the modifier and its head have independent other senses.
    """
    index = reading.units.index(unit)
    if index == 0:
        return False
    modifier = reading.units[index - 1]
    nominal = reg.plural_to_singular.get(
        unit.features.get("fold", ""), unit.features.get("fold", "")
    )
    return ("adjective" in modifier.senses()
            and _compatible_head_licenses_adjective(reading, modifier, reg)) and reg.attribute_applies_to(
        modifier.features.get("lemma", modifier.features.get("fold", "")), nominal
    )


def _quantity_licenses_noun(
    reading: Reading,
    unit: Unit,
    reg: Registry,
    resolved: dict[int, str] | None = None,
) -> bool:
    """An explicit cardinal or adnominal quantity word introduces a noun.

    An optional comparative delta stays inside the cardinal noun phrase.
    Ordinary interrogative subjects and verbal adverbs supply no license.
    """
    index = reading.units.index(unit)
    if index == 0:
        return False
    previous = reading.units[index - 1]
    if reg.word_in_category(previous.features.get("fold", ""), "adnominal_quantity_word"):
        return True
    if (
        reg.word_in_category(previous.features.get("fold", ""), "indefinite_subset_quantifier")
        and index >= 2
        and _eff_sense(reading.units[index - 2], resolved) in ("verb", "preposition")
    ):
        return True
    if (
        previous.sense() == "fraction"
        and index >= 2
        and reading.units[index - 2].sense() in ("verb", "preposition", "article")
    ):
        return True
    fold = unit.features.get("fold", "")
    if (
        previous.sense() == "value"
        and previous.features.get("value_kind") == "count"
        and reg.word_in_category(fold, "duration_measure")
        and index + 1 < len(reading.units)
        and reg.word_in_category(
            reading.units[index + 1].features.get("fold", ""),
            "duration_extent_descriptor",
        )
    ):
        return True
    if (
        "adjective" in previous.senses()
        and index >= 2
        and (
            reg.word_in_category(
                reading.units[index - 2].features.get("fold", ""), "adnominal_quantity_word"
            )
            or (
                reading.units[index - 2].sense() == "value"
                and reading.units[index - 2].features.get("value_kind") == "count"
            )
        )
    ):
        return True
    # Quantified compound noun head whose verb number disagrees with the
    # cardinal/plural quantity ("15 rubber bands", "6 fewer rubber bands",
    # "12 nail polishes", "10 glass bottles", "26 bottle caps",
    # "two queen size beds", "9 fewer green pens", "How many rubber bands",
    # "in four pound packages", "1 rubber band").
    entry = reg.lexicon.get(fold)
    verb_num = entry.number_for_sense("verb") if entry is not None else None
    if index >= 2 and verb_num in ("singular", "plural"):
        mod_cursor = index - 1
        crossed_mods = 0
        while mod_cursor >= 1 and crossed_mods < 3:
            m_u = reading.units[mod_cursor]
            m_eff = _eff_sense(m_u, resolved)
            is_mod = (
                m_eff == "adjective"
                or (
                    (m_eff == "noun" or ("noun" in m_u.senses() and "value" not in m_u.features))
                    and m_u.features.get("number") != "plural"
                    and m_u.features.get("value_kind") != "count"
                    and m_u.sense() not in ("verb", "preposition", "conjunction", "punct", "value", "article", "quantifier", "pronoun", "name")
                )
            )
            if not is_mod:
                break
            mod_cursor -= 1
            crossed_mods += 1
        if crossed_mods >= 1:
            left_idx = mod_cursor
            if (
                reg.word_in_category(reading.units[left_idx].features.get("fold", ""), "quantity_delta")
                and left_idx >= 1
            ):
                left_idx -= 1
            left = reading.units[left_idx]
            if (
                reg.word_in_category(left.features.get("fold", ""), "adnominal_quantity_word")
                and not reg.word_in_category(left.features.get("fold", ""), "mass_amount_interrogative")
                and verb_num == "singular"
            ):
                return True
            if left.sense() == "value" and left.features.get("value_kind") == "count":
                val = left.features.get("value")
                if (val != 1 and verb_num == "singular") or (val == 1 and verb_num == "plural"):
                    return True
    if (reg.word_in_category(previous.features.get("fold", ""), "group_total_quantifier")
            and reg.plural_to_singular.get(fold, fold) != fold):
        return True
    # A parallel count standard can itself be a plural/verb homograph, with an
    # optional adjective/singular-noun modifier ("than pink pens", "than
    # snowflake stamps", "than truck stamps"). Require both nominal heads, the
    # stated delta and a phrase boundary.
    if reg.plural_to_singular.get(fold, fold) != fold:
        rel_idx = index - 1
        if (
            rel_idx >= 1
            and not reg.word_in_category(reading.units[rel_idx].features.get("fold", ""), "relational_marker")
            and (
                _eff_sense(reading.units[rel_idx], resolved) == "adjective"
                or (
                    "noun" in reading.units[rel_idx].senses()
                    and reading.units[rel_idx].features.get("number") != "plural"
                    and reading.units[rel_idx].sense() not in ("verb", "preposition", "conjunction", "punct", "value")
                )
            )
        ):
            rel_idx -= 1
        if (
            rel_idx >= 3
            and reg.word_in_category(reading.units[rel_idx].features.get("fold", ""), "relational_marker")
            and (index + 1 == len(reading.units)
                 or reading.units[index + 1].sense() in {"punct", "conjunction", "preposition"})
        ):
            # Look back before `than` for `<count> <count_quantity_delta> [mod] <noun> [PP]`,
            # allowing an intervening prepositional modifier ("4 more books in the library
            # than cards") while stopping at clause boundaries or verbs.
            head = reading.units[rel_idx - 1]
            if "noun" in head.senses():
                for back in range(rel_idx - 2, 0, -1):
                    bu = reading.units[back]
                    if bu.sense() in ("punct", "conjunction") or (
                        bu.sense() == "verb" and "noun" not in bu.senses()
                    ):
                        break
                    if (
                        reg.word_in_category(bu.features.get("fold", ""), "count_quantity_delta")
                        and reading.units[back - 1].sense() == "value"
                        and reading.units[back - 1].features.get("value_kind") == "count"
                    ):
                        return True
    if reg.word_in_category(previous.features.get("fold", ""), "quantity_delta"):
        if index < 2:
            return False
        previous = reading.units[index - 2]
        if previous.sense() == "fraction" or "value" in previous.features:
            return True
    return previous.sense() == "value" and previous.features.get("value_kind") == "count"


def _measured_modifier_licenses_noun(reading: Reading, unit: Unit, reg: Registry) -> bool:
    """An explicit compatible measure modifies its nominal holder.

    Keep a quantified measure and its holder distinct: the measure's number
    describes an attribute, rather than counting holders or introducing a
    second finite predicate.
    """
    index = reading.units.index(unit)
    if index < 2:
        return False
    amount, measure = reading.units[index - 2:index]
    nominal = reg.plural_to_singular.get(
        unit.features.get("fold", ""), unit.features.get("fold", "")
    )
    return (
        amount.sense() == "value" and amount.features.get("value_kind") == "count"
        and "noun" in measure.senses() and measure.features.get("number") != "plural"
        and (
            reg.measure_applies_to_holder(measure.features.get("lemma", ""), nominal)
            or (
                any(
                    reg.word_in_category(measure.features.get("lemma", ""), d)
                    for d in reg.dimension_categories
                )
                and (entry := reg.lexicon.get(unit.features.get("fold", ""))) is not None
                and entry.number_for_sense("verb") == "plural"
                and index >= 3
                and reading.units[index - 3].sense() in ("article", "preposition")
            )
        )
    )


def _possessive_licenses_noun(reading: Reading, unit: Unit, reg: Registry) -> bool:
    """A possessive selects a distinct noun inflection, preserving clitic ambiguity."""
    from .patterns import is_bare_verb_form, is_finite_verb_form, is_past_participle_form

    if "verb" not in unit.senses():
        return False
    index = reading.units.index(unit)
    fold = unit.features.get("fold", "")
    lemma = reg.verb_lemmas.get(fold, fold)
    return (
        index > 0 and reading.units[index - 1].sense() == "possessive"
        and "adjective" not in unit.senses()
        and is_finite_verb_form(fold, lemma, reg)
        and not is_bare_verb_form(fold, lemma)
        and not is_past_participle_form(fold, lemma, reg)
    )


def _monetary_amount_head_licenses_noun(
    reading: Reading,
    unit: Unit,
    reg: Registry,
) -> bool:
    """`<count> <singular currency_unit> <monetary_amount_head>` ('50 dollar
    raise', '10 dollar fine') or `<counted currency_unit> <cashtoken>` ('$5
    bills', '$20 bills') unambiguously selects the nominal head even without
    a preceding article."""
    fold = unit.features.get("fold", "")
    lemma = reg.plural_to_singular.get(fold, fold)
    idx = reading.units.index(unit)
    if (
        idx >= 1
        and reg.word_in_category(lemma, "cashtoken")
        and reading.units[idx - 1].sense() == "noun"
        and reading.units[idx - 1].features.get("value_kind") == "count"
        and reg.word_in_category(
            reading.units[idx - 1].features.get("lemma", ""), "currency_unit"
        )
    ):
        return True
    if not reg.word_in_category(lemma, "monetary_amount_head"):
        return False
    if idx < 2:
        return False
    prev = reading.units[idx - 1]
    prev2 = reading.units[idx - 2]
    return (
        prev.sense() == "noun"
        and prev.features.get("number") != "plural"
        and reg.word_in_category(prev.features.get("lemma", ""), "currency_unit")
        and prev2.sense() == "value"
        and prev2.features.get("value_kind") == "count"
    )


def _quantifier_licenses_noun(
    reading: Reading,
    unit: Unit,
    reg: Registry,
    resolved: dict[int, str] | None = None,
) -> bool:
    """A non-floating quantifier ('Each box', 'both bags', 'of both bags',
    'every shift', 'Each following round') introduces a noun. Floating
    quantifiers after a plural subject or relative marker ('candles that each
    cost', 'Nora and Iris each buy') stay verbal."""
    idx = reading.units.index(unit)
    if idx == 0:
        return False
    q_idx = idx - 1
    crossed_adj = False
    while (
        q_idx > 0
        and (
            _eff_sense(reading.units[q_idx], resolved) == "adjective"
            or (
                "adjective" in reading.units[q_idx].senses()
                and idx + 1 < len(reading.units)
                and _eff_sense(reading.units[idx + 1], resolved) in ("modal", "auxiliary", "verb")
            )
        )
    ):
        crossed_adj = True
        q_idx -= 1
    prev = reading.units[q_idx]
    if _eff_sense(prev, resolved) != "quantifier":
        return False
    if q_idx == 0:
        return True
    before = reading.units[q_idx - 1]
    before_s = _eff_sense(before, resolved)
    if before_s == "complementizer":
        return not reg.word_in_category(prev.features.get("fold", ""), "distributive_quantifier")
    if before_s in ("verb", "preposition", "conjunction", "punct", "interrogative"):
        return True
    if crossed_adj:
        return True
    # A singular non-coordinated noun — or any noun object/adjunct after an
    # earlier finite verb ('Mira works 9 hours every shift for 4 shifts') —
    # cannot float a quantifier over a bare plural verb.
    if (
        before_s == "noun"
        and (
            (
                before.features.get("number") == "singular"
                and before.features.get("fold", "") not in reg.plural_to_singular
                and not (q_idx >= 2 and _eff_sense(reading.units[q_idx - 2], resolved) == "conjunction")
            )
            or any(_eff_sense(u, resolved) == "verb" for u in reading.units[:q_idx])
        )
        and (entry := reg.lexicon.get(unit.features.get("fold", ""))) is not None
        and entry.number_for_sense("verb") == "plural"
    ):
        return True
    return False


def _nominal_position_licenses_noun(
    reading: Reading,
    unit: Unit,
    reg: Registry,
    resolved_senses: dict[int, str] | None = None,
) -> bool:
    """One shared license for a nominal head and predicates depending on it."""
    return "noun" in unit.senses() and (
        _finite_verb_licenses_nonbare_noun_object(reading, unit, reg, resolved_senses)
        or _article_licenses_noun(reading, unit, reg, resolved_senses)
        or _quantifier_licenses_noun(reading, unit, reg, resolved_senses)
        or _monetary_amount_head_licenses_noun(reading, unit, reg)
        or _counted_compound_licenses_noun(reading, unit, reg, resolved_senses)
        or _compatible_modifier_licenses_noun(reading, unit, reg)
        or _quantity_licenses_noun(reading, unit, reg, resolved_senses)
        or _measured_modifier_licenses_noun(reading, unit, reg)
        or _possessive_licenses_noun(reading, unit, reg)
        or _adposition_licenses_noun(reading, unit, reg, resolved_senses)
    )


def _terminal_aggregate_licenses_aggregate(reading: Reading, unit: Unit, reg: Registry) -> bool:
    """A terminal aggregate follows the inverted quantity predicate.

    A predicate preceded by its own subject, and passive copular complexes,
    retain their verbal reading. Only an existing aggregate sense qualifies.
    """
    index = reading.units.index(unit)
    return (
        index > 0 and reading.units[0].sense() == "interrogative"
        and reg.word_in_category(unit.features.get("fold", ""), "group_total_marker")
        and reading.units[index - 1].sense() == "verb"
        and not reg.word_in_category(reading.units[index - 1].features.get("fold", ""), "copula")
        and all(u.sense() == "punct" for u in reading.units[index + 1:])
    )


def _nominal_role_licenses_noun(reading: Reading, unit: Unit, reg: Registry) -> bool:
    """A nominal object frame or a motion endpoint selects an existing noun.

    Possessive-looking pronouns alone are not enough: they can also be the
    subject of a bare verbal complement. A declared nominal theme frame is
    required. Endpoint nouns likewise need a source preposition or an actual
    motion/vehicle predicate before the goal preposition.
    """
    i = reading.units.index(unit)
    fold = unit.features.get("fold", "")
    word = reg.plural_to_singular.get(fold, fold)
    previous = reading.units[:i]
    if not previous:
        return False
    prev = previous[-1]
    prev_word = prev.features.get("lemma", prev.features.get("fold", ""))
    if reg.word_in_category(word, "nominal_activity"):
        if (i + 1 < len(reading.units) and reg.word_in_category(
                reading.units[i + 1].features.get("lemma", ""), "settlement_event")):
            return True
        cursor = i - 1
        while cursor >= 0 and reg.word_in_category(
                reading.units[cursor].features.get("lemma", ""), "nominal_activity_modifier"):
            cursor -= 1
        if (cursor > 0 and reg.word_in_category(
                reading.units[cursor].features.get("fold", ""), "possessive_determiner")
                and reg.word_in_category(reading.units[cursor - 1].features.get("fold", ""),
                                         "do_support_auxiliary")):
            return True
    if i >= 2 and reg.word_in_category(prev_word, "possessive_determiner"):
        verb = previous[-2]
        verb_word = verb.features.get("lemma", verb.features.get("fold", ""))
        if "verb" in verb.senses() and reg.word_in_category(verb_word, "nominal_object_verb"):
            return any("theme" in roles and reg.word_in_category(word, roles["theme"])
                       for _, roles in reg.selectional_frames(verb_word))
    if not reg.word_in_category(word, "nominal_location"):
        return False
    if (reg.word_in_category(prev_word, "possessive_determiner")
            and i + 1 < len(reading.units)
            and reg.word_in_category(reading.units[i + 1].features.get("fold", ""), "copula")):
        return True
    if reg.word_in_category(prev_word, "locative_source_preposition"):
        return True
    if not reg.word_in_category(prev_word, "locative_goal_preposition"):
        return False
    for candidate in reversed(previous[:-1]):
        lemma = candidate.features.get("lemma", candidate.features.get("fold", ""))
        if (reg.word_in_category(lemma, "journey_vehicle")
                or reg.word_in_category(lemma, "possessive_determiner")
                or reg.word_in_category(lemma, "return_direction_adverb")):
            continue
        return "verb" in candidate.senses() and (
            reg.word_in_category(lemma, "spatial_motion_verb")
            or reg.word_in_category(lemma, "journey_vehicle_verb"))
    return False


def _adposition_licenses_noun(
    reading: Reading,
    unit: Unit,
    reg: Registry,
    resolved: dict[int, str] | None = None,
) -> bool:
    """A governed noun is nominal; infinitives and verbal gerunds stay distinct.

    In "joules of work", a noun/verb trial otherwise ties: the verb trial can
    spuriously borrow the measured quantity as its subject and a later duration
    as its object. The governing word is DATA (`partitive` currently contains
    English `of`), while this function states only the grammatical structure.
    Articles/adjectives and one possessive determiner may intervene inside
    the governed noun phrase; a finite predicate cannot follow that partitive.
    """
    from .patterns import is_bare_verb_form, is_finite_verb_form, is_past_participle_form

    idx = reading.units.index(unit)
    next_u = reading.units[idx + 1] if idx + 1 < len(reading.units) else None
    next_s = _eff_sense(next_u, resolved) if next_u is not None else None
    unit_fold = unit.features.get("fold", "")
    unit_noun_lemma = reg.plural_to_singular.get(unit_fold, unit_fold)
    unit_noun_number = "plural" if unit_fold in reg.plural_to_singular else unit.features.get("number")
    unit_entry = reg.lexicon.get(unit_fold)
    # Parallel coordinated partitive heads ("cups of water and cups of flour",
    # "cups of water, cups of flour, and teaspoons of salt", "meters of wire
    # and meters of wood"): a noun/verb before `of <noun>` coordinated with an
    # earlier `<noun> of <noun>` is a nominal head, never a finite verb.
    if (
        idx >= 3
        and set(unit.senses()) == {"noun", "verb"}
        and (
            _eff_sense(reading.units[idx - 1], resolved) == "conjunction"
            or reading.units[idx - 1].surface == ","
        )
        and next_u is not None
        and _eff_sense(next_u, resolved) == "preposition"
        and reg.word_in_category(next_u.features.get("fold", ""), "partitive")
        and idx + 2 < len(reading.units)
        and "noun" in reading.units[idx + 2].senses()
        and any(
            _eff_sense(reading.units[k], resolved) == "preposition"
            and reg.word_in_category(reading.units[k].features.get("fold", ""), "partitive")
            and k > 0
            and "noun" in reading.units[k - 1].senses()
            for k in range(idx - 1)
        )
    ):
        return True
    crossed_possessive = False
    crossed_coord = False
    for offset, prev in enumerate(reversed(reading.units[:idx]), start=1):
        prev_idx = idx - offset
        sense = _eff_sense(prev, resolved)
        if sense in ("article", "adjective") or (
            sense is None
            and reg.word_in_category(prev.features.get("fold", ""), "area_unit_modifier")
        ):
            continue
        if (
            not crossed_coord
            and sense == "conjunction"
            and set(unit.senses()) == {"noun", "verb"}
            and (next_u is None or next_s in ("punct", "preposition"))
            and prev_idx > 0
            and reading.units[prev_idx - 1].sense() == "noun"
            and (
                reading.units[prev_idx - 1].features.get("number") == unit_noun_number
                or (
                    unit_entry is not None
                    and unit_entry.number_for_sense("verb") == "plural"
                    and (next_u is None or next_s == "punct")
                )
            )
        ):
            conj_noun = reading.units[prev_idx - 1]
            conj_lemma = conj_noun.features.get("lemma", conj_noun.features.get("fold", ""))
            shared_noun_cats = (
                set(reg.word_categories.get(conj_lemma, ()))
                & set(reg.word_categories.get(unit_noun_lemma, ()))
            )
            if any(reg.root_sense(cat) == "noun" and cat != "noun" for cat in shared_noun_cats):
                crossed_coord = True
                continue
        if crossed_coord and sense == "noun":
            # Step across the coordinated nominal head that matched above.
            crossed_coord = False
            continue
        if sense == "noun" and reg.attribute_applies_to(
            prev.features.get("lemma", prev.features.get("fold", "")),
            reg.plural_to_singular.get(unit.features.get("fold", ""), unit.features.get("fold", "")),
        ):
            # A declared nominal modifier remains inside the governed noun
            # phrase. Do not cross an arbitrary noun or a possible subject.
            continue
        if (
            sense == "noun"
            and prev.features.get("number") != "plural"
            and prev.features.get("value_kind") != "count"
            and set(unit.senses()) == {"noun", "verb"}
            and unit_entry is not None
            and unit_entry.number_for_sense("verb") == "singular"
            and prev_idx > 0
            and _eff_sense(reading.units[prev_idx - 1], resolved) == "preposition"
            and reg.word_in_category(reading.units[prev_idx - 1].features.get("fold", ""), "partitive")
            and (
                next_u is None
                or next_s in (
                    "complementizer", "particle", "punct", "preposition", "conjunction", "verb"
                )
                or (
                    next_s in ("name", "pronoun")
                    and idx + 2 < len(reading.units)
                    and "verb" in reading.units[idx + 2].senses()
                )
            )
            and any(_eff_sense(u, resolved) == "verb" for u in reading.units[:prev_idx - 1])
        ):
            # Inside a post-verbal partitive ("the number of candy bars that ..."),
            # a bare singular modifier + plural noun / 3sg verb is a compound NP.
            continue
        if sense == "quantifier":
            # A quantifier can itself finish the governed phrase. Cross it
            # only when the head's bare plural verb cannot agree with an
            # omitted singular distributive subject; otherwise keep both
            # grammatical possibilities available to the full construction.
            entry = reg.lexicon.get(unit.features.get("fold", ""))
            if (entry is not None and entry.number_for_sense("verb") == "plural"
                    and reg.word_in_category(prev.features.get("fold", ""), "distributive_quantifier")):
                continue
            return False
        if (not crossed_possessive and reg.word_in_category(
                prev.features.get("fold", ""), "possessive_determiner")):
            crossed_possessive = True
            continue
        word = prev.features.get("fold", "")
        if (
            sense == "particle"
            and reg.word_in_category(word, "equative_marker")
            and set(unit.senses()) == {"noun", "verb"}
            and (next_u is None or next_s in ("preposition", "punct", "conjunction"))
            and not unit_fold.endswith("ing")
            and not is_past_participle_form(
                unit_fold, reg.verb_lemmas.get(unit_fold, unit_fold), reg
            )
        ):
            return True
        return (
            sense in {"preposition", "rate"}
            or (sense is None and "preposition" in prev.senses() and "verb" not in prev.senses())
        ) and (
            reg.word_in_category(word, "partitive")
            or (
                set(unit.senses()) == {"noun", "verb"}
                and not (
                    reg.word_in_category(word, "infinitival_marker")
                    and is_bare_verb_form(unit_fold, reg.verb_lemmas.get(unit_fold, unit_fold))
                )
                and is_finite_verb_form(
                    unit.features.get("fold", ""), unit.features.get("lemma", ""), reg
                )
            )
            or (
                set(unit.senses()) == {"adjective", "noun"}
                and (next_u is None or "noun" not in next_u.senses())
            )
            or (
                set(unit.senses()) == {"adjective", "noun", "verb"}
                and not reg.word_in_category(word, "infinitival_marker")
                and (
                    next_u is None
                    or next_s in ("punct", "conjunction", "preposition")
                    or (
                        next_s == "verb"
                        and is_past_participle_form(
                            next_u.features.get("fold", ""),
                            next_u.features.get("lemma", ""),
                            reg,
                        )
                    )
                )
            )
            or (
                "modal" in unit.senses()
                and "noun" in unit.senses()
                and not reg.word_in_category(word, "infinitival_marker")
                and (next_u is None or "verb" not in next_u.senses())
            )
        )
    return False


_NON_DIRECT_OBJECT_GOVERNORS = (
    "copula",
    "plain_have_state",
    "bare_infinitive_governor",
    "perception_causative_verb",
    "activity_continuation_action",
    "nonactual_gerund_governor",
    "clausal_attitude_verb",
    "nonactual_infinitival_governor",
    "object_control_nonactual_verb",
    "predicative_linking_verb",
)


def _is_non_direct_object_governor(
    word: str, reg: Registry, *, include_perception: bool = True
) -> bool:
    """Whether `word` governs a verbal/clausal complement rather than an
    ordinary nominal direct object. Commercial `purchase` predicates that also
    have an object-control command sense (`ordered Tom to buy` vs `ordered
    ground beef`) still license nominal objects when not governing `to <V>`."""
    is_purchase = reg.word_in_category(word, "purchase")
    for c in _NON_DIRECT_OBJECT_GOVERNORS:
        if not include_perception and c == "perception_causative_verb":
            continue
        if is_purchase and c in ("nonactual_infinitival_governor", "object_control_nonactual_verb"):
            continue
        if reg.word_in_category(word, c):
            return True
    return False


def _finite_verb_licenses_nonbare_noun_object(
    reading: Reading,
    unit: Unit,
    reg: Registry | None = None,
    resolved_senses: dict[int, str] | None = None,
) -> bool:
    """Select a noun reading after a complete verbal predicate.

    English cannot place a second non-bare finite verb directly after a
    finite verb (``she planted plants``), nor a bare/plural noun homograph
    directly after a non-governing transitive verb or gerund at a phrase
    boundary (``cleaning houses.``, ``emits light at ...``, ``can sell water
    for ...``, ``ordered ground beef,``, ``selling candy bars compared to ...``).
    Bare verb-taking governors (``help``, ``let``, perception, copula,
    linking, aspectual, attitude) remain untouched.
    """

    from .patterns import is_bare_verb_form, is_finite_verb_form, is_past_participle_form

    if "verb" not in unit.senses():
        return False
    index = reading.units.index(unit)
    if index == 0:
        return False
    previous = reading.units[index - 1]
    next_u = reading.units[index + 1] if index + 1 < len(reading.units) else None
    current_fold = unit.features.get("fold", "")
    current_lemma = unit.features.get("lemma", current_fold)
    prev_is_verb = previous.senses() == ["verb"] or (
        resolved_senses is not None and resolved_senses.get(previous.uid) == "verb"
    )
    if reg is not None:
        # Parallel priced-item list ("bread for $2, butter for $3, ...").
        prev_is_priced = (
            "value" in previous.features
            and reg.word_in_category(previous.features.get("lemma", ""), "currency_measure")
        ) or (
            previous.surface == ","
            and index >= 2
            and "value" in reading.units[index - 2].features
            and reg.word_in_category(
                reading.units[index - 2].features.get("lemma", ""), "currency_measure"
            )
        )
        if (
            prev_is_priced
            and index + 2 < len(reading.units)
            and _eff_sense(reading.units[index + 1], resolved_senses) == "preposition"
            and "value" in reading.units[index + 2].features
            and reg.word_in_category(
                reading.units[index + 2].features.get("lemma", ""), "currency_measure"
            )
        ):
            return True
        # Compound object head after a non-clausal transitive verb ("selling
        # candy bars compared to Marvin", "Nora makes clay models of birds").
        if (
            previous.sense() == "noun"
            and previous.features.get("number") != "plural"
            and previous.features.get("value_kind") != "count"
            and index >= 2
            and (
                reading.units[index - 2].senses() == ["verb"]
                or (resolved_senses is not None and resolved_senses.get(reading.units[index - 2].uid) == "verb")
            )
            and (next_u is None or _eff_sense(next_u, resolved_senses) in ("preposition", "punct", "conjunction"))
            and (entry := reg.lexicon.get(current_fold)) is not None
            and entry.number_for_sense("verb") == "singular"
        ):
            gov_lemma = reading.units[index - 2].features.get(
                "lemma", reading.units[index - 2].features.get("fold", "")
            )
            if not _is_non_direct_object_governor(gov_lemma, reg, include_perception=False):
                return True
        # Coordinated compound object ("eating cookies and chocolate cake and..."):
        # a singular noun modifier after a conjunction + prior verbal object cannot
        # govern a bare plural verb before a conjunction/preposition/punct.
        if (
            previous.sense() == "noun"
            and previous.features.get("number") == "singular"
            and previous.features.get("fold", "") not in reg.plural_to_singular
            and index >= 4
            and _eff_sense(reading.units[index - 2], resolved_senses) == "conjunction"
            and _eff_sense(reading.units[index - 3], resolved_senses) == "noun"
            and _eff_sense(reading.units[index - 4], resolved_senses) == "verb"
            and (entry := reg.lexicon.get(current_fold)) is not None
            and entry.number_for_sense("verb") == "plural"
            and (next_u is None or _eff_sense(next_u, resolved_senses) in ("preposition", "punct", "conjunction"))
        ):
            return True
    if not prev_is_verb:
        return False
    previous_fold = previous.features.get("fold", "")
    previous_lemma = (
        reg.verb_lemmas.get(previous_fold, previous.features.get("lemma", previous_fold))
        if reg is not None
        else previous.features.get("lemma", previous_fold)
    )
    if reg is not None and any(
        _is_non_direct_object_governor(w, reg, include_perception=False)
        for w in (previous_fold, previous_lemma)
    ):
        # No non-copular verb — including `plain_have_state` ('have bicycles'),
        # `nonactual_infinitival_governor` ('arranged chairs at the school'), or
        # `nonactual_gerund_governor` ('prevent delays?') — can take an
        # immediately adjacent 3sg -s finite verb as its direct complement.
        if (
            not any(reg.word_in_category(w, "copula") for w in (previous_fold, previous_lemma))
            and not is_past_participle_form(
                current_fold, reg.verb_lemmas.get(current_fold, current_lemma), reg
            )
            and current_fold in reg.plural_to_singular
            and (entry := reg.lexicon.get(current_fold)) is not None
            and entry.number_for_sense("verb") == "singular"
            and (
                next_u is None
                or _eff_sense(next_u, resolved_senses)
                in ("punct", "preposition", "conjunction", "wh_which", "complementizer", "particle")
            )
        ):
            return True
        return False
    if (
        not (
            current_fold.endswith("ing")
            and next_u is not None
            and (
                _eff_sense(next_u, resolved_senses) in ("value", "article")
                or "value" in next_u.features
                or (
                    reg is not None
                    and reg.word_in_category(next_u.features.get("fold", ""), "possessive_determiner")
                )
            )
        )
        and not is_bare_verb_form(current_fold, current_lemma)
        and is_finite_verb_form(previous_fold, previous_lemma, reg)
    ):
        return True
    if reg is None:
        return False
    # A perception/causative verb ("made Tom build") takes an intervening
    # subject NP before a bare infinitive, never an immediate bare verb;
    # a singular noun/verb homograph directly after it before an unambiguous
    # noun head ("made wax sculptures") is a compound-object modifier.
    if any(
        reg.word_in_category(w, "perception_causative_verb")
        for w in (previous_fold, previous_lemma)
    ):
        return (
            next_u is not None
            and next_u.senses() == ["noun"]
            and "adjective" not in unit.senses()
            and unit.features.get("number") != "plural"
            and not current_fold.endswith("ing")
            and not is_past_participle_form(
                current_fold, reg.verb_lemmas.get(current_fold, current_lemma), reg
            )
        )
    verb_lemma = reg.verb_lemmas.get(current_fold, current_lemma)
    if current_fold.endswith("ing") or is_past_participle_form(current_fold, verb_lemma, reg):
        return False
    if next_u is None or _eff_sense(next_u, resolved_senses) in (
        "punct", "preposition", "conjunction", "wh_which", "complementizer", "particle",
    ):
        return True
    return next_u.senses() == ["noun"] and "adjective" not in unit.senses()


def _compatible_head_licenses_adjective(
    reading: Reading, unit: Unit, reg: Registry
) -> bool:
    """A declared compatible noun head selects an adjective reading.

    Some ordinary attributive words also have independent noun readings
    ("science courses", "business courses"). Obligation coverage alone
    cannot distinguish the two senses because neither carries an obligation.
    The project compatibility table is already the lexical authority for the
    modifier/head pair, so an immediately following noun head makes that
    declared adjective reading deterministic without a general part-of-speech
    preference.
    """

    index = reading.units.index(unit)
    if index + 1 >= len(reading.units):
        return False
    head = reading.units[index + 1]
    # The same nominal head may follow one explicit cardinal before count
    # condensation ("next 60 parcels"). Do not cross other modifiers,
    # punctuation or predicates to manufacture an adjective attachment.
    if head.features.get("value_kind") == "count" and head.sense() == "value":
        # A verb/adjective homograph ("hidden 3 coins", "occupied 2 rooms")
        # before a count is verbal unless licensed by an article/possessive
        # ("the next 60 parcels").
        if "verb" in unit.senses() and not (
            index > 0
            and (
                reading.units[index - 1].sense() == "article"
                or reg.word_in_category(
                    reading.units[index - 1].features.get("fold", ""),
                    "possessive_determiner",
                )
            )
        ):
            return False
        if index + 2 >= len(reading.units):
            return False
        head = reading.units[index + 2]
    if "noun" not in head.senses():
        return False
    # `<cardinal count> <[adj, verb]> <unambiguous noun>` ("6 flavored sodas",
    # "3 cracked mugs", "4 known facts"): a cardinal count cannot directly
    # govern a verb before a bare noun head; the participle is adjectival.
    if (
        index > 0
        and set(unit.senses()) == {"adjective", "verb"}
        and reading.units[index - 1].sense() == "value"
        and reading.units[index - 1].features.get("value_kind") == "count"
        and head.senses() == ["noun"]
    ):
        return True
    modifier = (
        unit.features.get("fold", "")
        if "verb" in unit.senses()
        else unit.features.get("lemma", unit.features.get("fold", ""))
    )
    head_fold = head.features.get("fold", "")
    head_word = reg.plural_to_singular.get(head_fold, head_fold)
    return reg.attribute_applies_to(modifier, head_word)


def _compatible_predicate_licenses_adverb(reading: Reading, unit: Unit, reg: Registry) -> bool:
    """A declared adverb/verb relationship resolves a non-prenominal adjunct.

    This is the predicate-side counterpart of adjective/head compatibility.
    Multiple possible predicates or a following noun retain the ambiguity.
    """
    index = reading.units.index(unit)
    if index + 1 < len(reading.units) and "noun" in reading.units[index + 1].senses():
        return False
    predicates = [
        v for v in reading.units if v.sense() == "verb"
        and not _crosses_clause_boundary(reading, unit, v)
        and not any(u.sense() == "conjunction"
                    and min(unit.span[0], v.span[0]) < u.span[0] < max(unit.span[0], v.span[0])
                    # A coordinated object may elide the shared predicate.
                    # Only an explicit predicate opens a new verbal clause.
                    and any(p.sense() == "verb" and u.span[0] < p.span[0]
                            <= max(unit.span[0], v.span[0]) for p in reading.units)
                    for u in reading.units)
    ]
    return len(predicates) == 1 and reg.adverb_applies_to_verb(
        unit.features.get("lemma", unit.features.get("fold", "")),
        predicates[0].features.get("fold", ""),
    )


def _state_licenses_terminal_remnant_adjective(
    reading: Reading,
    unit: Unit,
    reg: Registry,
    resolved: dict[int, str] | None = None,
) -> bool:
    """Preserve an explicitly declared terminal remnant adjective.

    Some past-tense verbs are adjective homographs. A pack member of
    ``remnant_adj`` following a declared state predicate, with no following
    nominal argument, retains the established adjective reading ("are left",
    "have money left"). Outside that frame ordinary obligation coverage may
    select the verb reading ("nobody left the garden").
    """

    fold = unit.features.get("fold", "")
    if not reg.word_in_category(fold, "remnant_adj"):
        return False
    index = reading.units.index(unit)
    if index == 0:
        return False
    if any(
        _eff_sense(later, resolved) in ("article", "noun", "name", "pronoun")
        or (
            "noun" in later.senses()
            and _adposition_licenses_noun(reading, later, reg, resolved)
        )
        for later in reading.units[index + 1 :]
        if later.sense() != "punct"
    ):
        return False
    return any(
        reg.word_in_category(
            previous.features.get("lemma", previous.features.get("fold", "")),
            "state",
        )
        or reg.word_in_category(previous.features.get("fold", ""), "state")
        for previous in reading.units[:index]
    )


def _nominal_subject_licenses_modal(
    reading: Reading,
    unit: Unit,
    resolved_senses: dict[int, str] | None = None,
) -> bool:
    """Resolve a modal/noun homograph in ordinary subject-modal-verb order.

    The decision is purely grammatical: a nominal immediately to the left and
    a verb immediately to the right make this the modal position.  An article
    to the left ("the can fell") therefore retains the noun reading.
    """

    index = reading.units.index(unit)
    if index == 0 or index + 1 >= len(reading.units):
        return False
    left = reading.units[index - 1]
    right = reading.units[index + 1]
    return _eff_sense(left, resolved_senses) in ("noun", "name", "pronoun") and "verb" in right.senses()


def _priced_subject_licenses_verb(reading: Reading, unit: Unit, reg: Registry) -> bool:
    """A nominal subject, price predicate, currency amount and infinitive.

    The adjective/article boundary still keeps nominal cost phrases nominal.
    This only selects an existing verb sense; vocabulary stays pack-owned.
    """
    index = reading.units.index(unit)
    if index == 0 or index + 3 >= len(reading.units):
        return False
    left, right = reading.units[index - 1], reading.units[index + 1]
    marker, activity = reading.units[index + 2:index + 4]
    from .patterns import is_bare_verb_form

    return (left.sense() in ("noun", "name", "pronoun")
            and reg.word_in_category(unit.features.get("lemma", ""), "price_verb")
            and reg.word_in_category(right.features.get("lemma", ""), "currency_measure")
            and "value" in right.features
            and reg.word_in_category(marker.features.get("lemma", ""), "infinitival_marker")
            and "verb" in activity.senses()
            and is_bare_verb_form(activity.features.get("fold", ""),
                                  activity.features.get("lemma", "")))


def _infinitive_licenses_count_homograph(reading: Reading, unit: Unit, reg: Registry) -> bool:
    """A bare infinitive is not an undetermined singular count-noun use."""
    from .patterns import is_bare_verb_form

    index = reading.units.index(unit)
    fold = unit.features.get("fold", "")
    lemma = unit.features.get("lemma", "")
    if not (
        index > 0
        and reg.word_in_category(reading.units[index - 1].features.get("lemma", ""), "infinitival_marker")
        and is_bare_verb_form(fold, lemma)
    ):
        return False
    if reg.word_in_category(lemma, "determiner_required_noun") or (
        index > 1 and (
            reg.word_in_category(
                reading.units[index - 2].features.get("lemma", ""), "infinitive_complement_predicate"
            )
            or reg.word_in_category(
                reading.units[index - 2].features.get("lemma", ""), "plain_have_state"
            )
        )
    ):
        return True
    is_loc_noun = (
        reg.word_in_category(fold, "nominal_location")
        or reg.word_in_category(fold, "mixture_substance")
        or reg.word_in_category(fold, "mass_quantity_noun")
    )
    if index + 1 < len(reading.units):
        nxt = reading.units[index + 1]
        nxt_fold = nxt.features.get("fold", "")
        if (
            nxt.sense() in ("article", "value", "fraction", "name")
            or reg.word_in_category(nxt_fold, "possessive_determiner")
            or reg.word_in_category(nxt_fold, "animate_object_pronoun")
            or (
                reg.word_in_category(fold, "bare_infinitive_governor")
                and "verb" in nxt.senses()
            )
            or (not is_loc_noun and nxt.sense() == "adverb")
            or (
                not is_loc_noun
                and reg.word_in_category(nxt_fold, "verb_particle")
                and index + 2 < len(reading.units)
                and (
                    reading.units[index + 2].sense() in ("noun", "article", "value", "pronoun")
                    or "noun" in reading.units[index + 2].senses()
                    or reg.word_in_category(
                        reading.units[index + 2].features.get("fold", ""),
                        "possessive_determiner",
                    )
                )
            )
            or (
                not is_loc_noun
                and index > 1
                and reading.units[index - 2].sense() == "verb"
                and not reg.word_in_category(
                    reading.units[index - 2].features.get("lemma", ""),
                    "spatial_motion_verb",
                )
                and nxt.sense() == "noun"
                and nxt.features.get("number") == "plural"
                and (
                    index + 2 >= len(reading.units)
                    or reading.units[index + 2].sense() in ("preposition", "punct", "conjunction")
                )
            )
            or (
                not is_loc_noun
                and (
                    fold in reg.singular_to_plural
                    or (index > 1 and reading.units[index - 2].sense() == "verb")
                )
                and nxt.sense() == "preposition"
                and not (
                    index > 1
                    and reg.word_in_category(
                        reading.units[index - 2].features.get("lemma", ""),
                        "spatial_motion_verb",
                    )
                )
            )
            or (
                not is_loc_noun
                and index > 1
                and (
                    (
                        "verb" in reading.units[index - 2].senses()
                        and not reg.word_in_category(
                            reading.units[index - 2].features.get("lemma", ""),
                            "spatial_motion_verb",
                        )
                    )
                    or (
                        "noun" in reading.units[index - 2].senses()
                        and any("verb" in p.senses() for p in reading.units[:index - 2])
                    )
                )
                and nxt.sense() in ("punct", "conjunction")
            )
        ):
            return True
    return False


def _universal_subject_licenses_verb(reading: Reading, index: int, reg: Registry) -> bool:
    """A quantified open class can supply a subject before a determined object.

    The ordinary obligation scorer cannot attach a verb to an unknown
    class head. Require independent quantifier agreement and a separate
    object noun phrase before preferring the verbal homograph.
    """
    if index != 2 or len(reading.units) < 5:
        return False
    quantifier, head, verb, article, obj = reading.units[:5]
    if (head.senses() or article.sense() != "article" or "noun" not in obj.senses()
            or not reg.word_in_category(verb.features.get("lemma", ""), "determiner_required_noun")):
        return False
    entry = reg.lexicon.get(verb.surface.casefold())
    if not entry:
        return False
    number = entry.number_for_sense("verb")
    marker = quantifier.features.get("lemma", "")
    return (number == "plural" and reg.word_in_category(marker, "universal_plural_quantifier")
            or number == "singular" and reg.word_in_category(marker, "universal_member_quantifier"))


def _temporal_participle_with_object(reading: Reading, index: int, reg: Registry) -> bool:
    """A temporal marker and a named object license an intervening verbal participle."""
    if not 0 < index < len(reading.units) - 1:
        return False
    marker, predicate = reading.units[index - 1:index + 1]
    fold = predicate.features.get("fold", "")
    if (not reg.word_in_category(marker.features.get("fold", ""), "temporal_before_preposition")
            or "verb" not in predicate.senses() or not fold.endswith("ing")
            or reg.verb_lemmas.get(fold, fold) == fold):
        return False
    tail = reading.units[index + 1:]
    return (tail[0].sense() == "name" or len(tail) >= 3
            and reg.word_in_category(tail[0].features.get("fold", ""), "possessive_determiner")
            and reg.word_in_category(tail[1].features.get("lemma", ""), "personal_relation_role")
            and tail[2].sense() == "name")


def _governed_participle_licenses_verb(
    reading: Reading, unit: Unit, reg: Registry
) -> bool:
    """Resolve a verbal -ing complement after its declared governor.

    Copular progressives and continuation predicates license an existing
    verb sense. An intervening determiner keeps a gerund nominal.
    """

    fold = unit.features.get("fold", "")
    lemma = reg.verb_lemmas.get(fold, unit.features.get("lemma", fold))
    if not fold.endswith("ing") or fold == lemma:
        return False
    index = reading.units.index(unit)
    if _temporal_participle_with_object(reading, index, reg):
        return True
    for previous in reversed(reading.units[:index]):
        if previous.sense() in ("adverb", "punct"):
            continue
        previous_fold = previous.features.get("fold", "")
        previous_lemma = previous.features.get("lemma", previous_fold)
        if (
            "adjective" in unit.senses()
            and any(reg.root_sense(cat) == "adjective" for cat in reg.word_categories.get(fold, ()))
            and not any(reg.root_sense(cat) == "verb" for cat in reg.word_categories.get(fold, ()))
            and (
                index + 1 == len(reading.units)
                or reading.units[index + 1].sense() in ("punct", "conjunction")
                or "noun" in reading.units[index + 1].senses()
            )
            and (
                reg.word_in_category(previous_fold, "copula")
                or reg.word_in_category(previous_lemma, "copula")
            )
        ):
            return False
        return any(
            reg.word_in_category(word, category)
            for word in (previous_fold, previous_lemma)
            for category in ("copula", "activity_continuation_action")
        )
    return False


def _nominal_description_list(reading: Reading, reg: Registry) -> set[int]:
    """Declared noun modifiers coordinated before one shared attribute head.

    A finite possession predicate and two or more compatible, separated
    descriptors license noun senses throughout the list. Ordinary verbal
    uses of the same surfaces receive no new license.
    """
    licensed = set()
    units = reading.units
    for end, head in enumerate(units):
        noun = reg.plural_to_singular.get(head.features.get("fold", ""),
                                         head.features.get("fold", ""))
        if "noun" not in head.senses() or not reg.word_in_category(noun, "nominal_attribute_noun"):
            continue
        members = []
        need_member = True
        index = end - 1
        while index >= 0:
            unit = units[index]
            word = reg.plural_to_singular.get(unit.features.get("fold", ""),
                                             unit.features.get("fold", ""))
            if "noun" in unit.senses() and reg.attribute_applies_to(word, noun) and need_member:
                members.append(unit.uid)
                need_member = False
            elif ((unit.sense() == "punct" and unit.surface == ",")
                  or reg.word_in_category(word, "holder_list_conjunction")):
                need_member = True
            else:
                break
            index -= 1
        if (len(members) >= 2 and not need_member and index >= 0
                and reg.word_in_category(units[index].features.get("lemma", ""), "plain_have_state")):
            licensed.update(members)
            licensed.add(head.uid)
            by_uid = {u.uid: u for u in units}
            reading.record("nominal-description-list", head, {
                "nominal_description_qualifiers": tuple(
                    reg.plural_to_singular.get(by_uid[uid].features.get("fold", ""),
                                               by_uid[uid].features.get("fold", ""))
                    for uid in reversed(members)
                ),
            }, "coordinated descriptors retain every named attribute")
    return licensed


def _subordinator_governs_finite_clause(
    reading: Reading,
    index: int,
    reg: Registry,
    resolved: dict[int, str],
) -> bool:
    """Whether a preposition/conjunction homograph introduces a finite clause.

    Temporal subordinators ('after', 'before', 'until', 'till', 'notwithstanding')
    resolve to 'conjunction' when followed by an overt subject + finite verb
    before the next clause boundary ('After Tom bought 5 books, ...', 'until
    Mary arrived'), and stay 'preposition' before NPs, times, or -ing gerunds
    ('after 3 hours', 'after downloading 300 files', 'before noon').
    Non-temporal 'for'/'except' resolve to 'conjunction' only before a
    complementizer ('except that ...') or after a comma before a full finite
    clause (', for he was tired.').
    """
    from .patterns import is_finite_verb_form

    units = reading.units
    if index + 1 >= len(units):
        return False
    u = units[index]
    fold = u.features.get("fold", "")
    nxt = units[index + 1]
    nxt_fold = nxt.features.get("fold", "")
    if nxt_fold.endswith("ing") and "verb" in nxt.senses() and reg.verb_lemmas.get(nxt_fold, nxt_fold) != nxt_fold:
        return False
    is_temporal_sub = reg.word_in_category(fold, "temporal_subordinator_conjunction")
    scan_start = index + 1
    if not is_temporal_sub:
        if nxt.sense() == "complementizer":
            scan_start = index + 2
        elif index == 0 or units[index - 1].surface != ",":
            return False

    seen_subject = False
    for j in range(scan_start, len(units)):
        cur = units[j]
        c_sense = resolved.get(cur.uid) or cur.sense()
        if cur.surface in (".", ",", "?", "!", ";") or c_sense in ("complementizer", "wh_which", "conjunction"):
            break
        if c_sense in ("name", "pronoun", "noun"):
            seen_subject = True
            continue
        if c_sense == "article" and seen_subject and j > scan_start and units[j - 1].sense() != "preposition":
            break
        if c_sense in ("article", "adjective", "value", "quantifier", "ordinal"):
            continue
        if seen_subject and c_sense in ("auxiliary", "modal"):
            return True
        if seen_subject and (
            c_sense == "verb"
            or (
                "verb" in cur.senses()
                and is_finite_verb_form(
                    cur.features.get("fold", ""),
                    reg.verb_lemmas.get(cur.features.get("fold", ""), cur.features.get("fold", "")),
                    reg,
                )
                and not cur.features.get("fold", "").endswith("ing")
                and units[j - 1].sense() != "article"
                and not reg.word_in_category(units[j - 1].features.get("fold", ""), "possessive_determiner")
            )
        ):
            cur_fold = cur.features.get("fold", "")
            if cur_fold.endswith("ing") and reg.verb_lemmas.get(cur_fold, cur_fold) != cur_fold:
                continue
            return True
    return False


def _auxiliary_licenses_bare_verb(
    reading: Reading,
    unit: Unit,
    reg: Registry,
    resolved_senses: dict[int, str] | None = None,
) -> bool:
    """An auxiliary selects a bare predicate, also across an inverted subject.

    Do not confuse a possessive determiner with that subject: this filter
    must not force its following noun into a verb. It chooses an existing sense,
    never guesses the predicate from its spelling or the question's topic.
    """
    fold = unit.features.get("fold", "")
    if fold != unit.features.get("lemma", fold):
        return False
    index = reading.units.index(unit) - 1
    while index >= 0 and _eff_sense(reading.units[index], resolved_senses) in {"adverb", "negator"}:
        index -= 1
    if index < 0:
        return False
    previous = reading.units[index]
    prev_sense = _eff_sense(previous, resolved_senses)
    if prev_sense in {"auxiliary", "modal"} or "auxiliary" in previous.senses():
        # Direct adjacency is declarative only with an overt subject on the
        # left (allowing an intervening frequency/manner adverb like
        # "Artists generally do not visit parks."). In an inverted question the
        # next noun may BE the subject.
        subj_i = index - 1
        while subj_i >= 0 and _eff_sense(reading.units[subj_i], resolved_senses) in {"adverb", "negator"}:
            subj_i -= 1
        return subj_i >= 0 and _eff_sense(reading.units[subj_i], resolved_senses) in {"name", "noun", "pronoun"}
    if (previous.sense() == "article"
            and index > 0
            and (reading.units[index - 1].sense() in {"auxiliary", "modal"} or "auxiliary" in reading.units[index - 1].senses())
            and reg.word_in_category(previous.features.get("fold", ""), "demonstrative_determiner")):
        # Standalone demonstrative inverted subject after an auxiliary ("What
        # does this mean?", "Will those work?"): the following bare form is the
        # main verb, not a noun determined by the demonstrative.
        return True
    unit_idx = reading.units.index(unit)
    next_is_bare_verb = (
        unit_idx + 1 < len(reading.units)
        and "verb" in reading.units[unit_idx + 1].senses()
        and reading.units[unit_idx + 1].features.get("fold", "")
        == reading.units[unit_idx + 1].features.get(
            "lemma", reading.units[unit_idx + 1].features.get("fold", "")
        )
    )
    prev_can_be_subject = (
        prev_sense in {"name", "noun", "pronoun"}
        or (
            set(previous.senses()) == {"adjective", "noun"}
            and index > 0
            and _eff_sense(reading.units[index - 1], resolved_senses) == "article"
            and not ("noun" in unit.senses() and next_is_bare_verb)
        )
    )
    if (
        not prev_can_be_subject
        or reg.word_in_category(previous.features.get("fold", ""), "possessive_determiner")
    ):
        return False
    index -= 1
    while index >= 0:
        cur = reading.units[index]
        cur_s = _eff_sense(cur, resolved_senses)
        if cur_s in {"article", "adjective", "quantifier"} or reg.word_in_category(
            cur.features.get("fold", ""), "possessive_determiner"
        ):
            index -= 1
            continue
        if cur_s == "preposition" and index > 0 and _eff_sense(reading.units[index - 1], resolved_senses) in {"name", "noun", "pronoun"}:
            # Post-modifying PP inside an inverted subject ("does each student
            # in the first class pay?"): walk past the PP to the subject head.
            index -= 2
            continue
        if (
            (cur_s == "conjunction" or cur.surface == ",")
            and index > 0
            and _eff_sense(reading.units[index - 1], resolved_senses) in {"name", "noun", "pronoun"}
            and not reg.word_in_category(
                reading.units[index - 1].features.get("fold", ""), "possessive_determiner"
            )
        ):
            index -= 2
            continue
        break
    return index >= 0 and (
        _eff_sense(reading.units[index], resolved_senses) in {"auxiliary", "modal"}
        or "auxiliary" in reading.units[index].senses()
    )


def disambiguate(reading: Reading, reg: Registry) -> Reading:
    """Commit one sense per multi-sense unit: the assignment with the best
    obligation coverage wins, and only a unique winner commits."""
    def selected_features(unit, sense):
        features = {"senses": [sense]}
        if sense in ("adjective", "preposition", "adverb") and "verb" in unit.senses():
            # The verb's inflection does not change a non-verbal sense's identity.
            features["lemma"] = unit.features["fold"]
        elif sense == "noun" and "verb" in unit.senses():
            # A verbal inflection is not the noun's lexical identity.
            # Recover the declared noun head after choosing that sense.
            fold = unit.features.get("fold", "")
            features["lemma"] = reg.plural_to_singular.get(fold, fold)
            if fold in reg.plural_to_singular:
                features["number"] = "plural"
        elif sense == "verb" and "noun" in unit.senses():
            fold = unit.features.get("fold", "")
            features["lemma"] = reg.verb_lemmas.get(fold, fold)
            if fold in reg.plural_to_singular:
                entry = reg.lexicon.get(fold)
                features["number"] = (
                    entry.verb.number if entry and entry.verb and entry.verb.number
                    else entry.number if entry and entry.number else "singular"
                )
        return features

    # Pass 0: deterministically commit non-verbal preposition homographs
    # (prep/adv/conj/adj/noun) before the main loop so every helper sees their
    # resolved sense and unrelated ties never leave a preposition ambiguous.
    pre_resolved: list[tuple[Unit, str]] = []
    pre_map: dict[int, str] = {}
    for index, u in enumerate(reading.units):
        u_senses = u.senses()
        if len(u_senses) <= 1 or "preposition" not in u_senses or "verb" in u_senses:
            continue
        prev_u = reading.units[index - 1] if index > 0 else None
        next_u = reading.units[index + 1] if index + 1 < len(reading.units) else None
        fold = u.features.get("fold", "")
        chosen: str | None = None
        if "adjective" in u_senses:
            if (
                next_u is not None
                and (
                    (
                        prev_u is not None
                        and (
                            prev_u.sense() in ("article", "value", "possessive")
                            or reg.word_in_category(prev_u.features.get("fold", ""), "possessive_determiner")
                        )
                        and (
                            "noun" in next_u.senses()
                            or (
                                next_u.sense() == "value"
                                and index + 2 < len(reading.units)
                                and "noun" in reading.units[index + 2].senses()
                                and reg.word_in_category(fold, "accumulation_period_descriptor")
                            )
                        )
                    )
                    or (
                        prev_u is None
                        and next_u.sense() == "value"
                        and index + 2 < len(reading.units)
                        and "noun" in reading.units[index + 2].senses()
                        and reg.word_in_category(fold, "accumulation_period_descriptor")
                    )
                )
            ):
                chosen = "adjective"
            else:
                cursor = index - 1
                while cursor >= 0 and (
                    reading.units[cursor].sense() in ("adverb", "negator")
                    or "adverb" in reading.units[cursor].senses()
                ):
                    cursor -= 1
                if (
                    cursor >= 0
                    and reading.units[cursor].sense() == "verb"
                    and (
                        reg.word_in_category(reading.units[cursor].features.get("fold", ""), "copula")
                        or reg.word_in_category(
                            reading.units[cursor].features.get("lemma", ""),
                            "predicative_linking_verb",
                        )
                    )
                    and (next_u is None or next_u.sense() in ("punct", "conjunction", "preposition"))
                ):
                    chosen = "adjective"
        if (
            chosen is None
            and "noun" in u_senses
            and prev_u is not None
            and (
                prev_u.sense() in ("article", "possessive")
                or reg.word_in_category(prev_u.features.get("fold", ""), "possessive_determiner")
            )
        ):
            chosen = "noun"
        if chosen is None and "conjunction" in u_senses and _subordinator_governs_finite_clause(
            reading, index, reg, pre_map
        ):
            chosen = "conjunction"
        if chosen is None and "adverb" in u_senses:
            next_is_prep_after_conj = (
                next_u is not None
                and next_u.sense() == "conjunction"
                and index + 2 < len(reading.units)
                and "preposition" in reading.units[index + 2].senses()
            )
            next_is_infinitival_to = (
                next_u is not None
                and reg.word_in_category(next_u.features.get("fold", ""), "infinitival_marker")
                and index + 2 < len(reading.units)
                and "verb" in reading.units[index + 2].senses()
            )
            next_is_object_bearing_prep = (
                next_u is not None
                and not next_is_infinitival_to
                and (
                    next_u.sense() == "preposition"
                    or (
                        "preposition" in next_u.senses()
                        and "verb" not in next_u.senses()
                        and index + 2 < len(reading.units)
                        and reading.units[index + 2].sense() not in ("punct", "conjunction")
                    )
                )
            )
            if (
                next_u is None
                or next_u.sense() == "punct"
                or (next_u.sense() == "conjunction" and not next_is_prep_after_conj)
                or next_is_object_bearing_prep
                or next_u.sense() == "adverb"
            ):
                chosen = "adverb"
        if chosen is None:
            chosen = "preposition"
        pre_map[u.uid] = chosen
        pre_resolved.append((u, chosen))
    for u, chosen in pre_resolved:
        reading.record(
            "assign-sense",
            u,
            selected_features(u, chosen),
            "local grammar uniquely licenses this sense",
        )

    # Disambiguate participial/verbal conditional subordinators
    # ("Assuming/Supposing/Providing/Given/Granted (that) P, Q" vs
    # "Tom is providing 5 apples" / "The book was given to Tom").
    cond_resolved: list[tuple[Unit, str]] = []
    for index, u in enumerate(reading.units):
        u_senses = u.senses()
        fold = u.features.get("fold", "")
        if (
            len(u_senses) > 1
            and "conjunction" in u_senses
            and "verb" in u_senses
            and reg.word_in_category(fold, "conditional_subordinator")
        ):
            prev_u = reading.units[index - 1] if index > 0 else None
            next_u = reading.units[index + 1] if index + 1 < len(reading.units) else None
            cursor = index - 1
            while cursor >= 0 and reading.units[cursor].sense() in ("adverb", "negator"):
                cursor -= 1
            u_entry = reg.lexicon.get(fold)
            u_is_pp = bool(u_entry and u_entry.verb and u_entry.verb.past_participle)
            if cursor >= 0 and (
                reading.units[cursor].sense() in ("auxiliary", "modal")
                or (
                    reading.units[cursor].sense() == "verb"
                    and (
                        reg.word_in_category(reading.units[cursor].features.get("fold", ""), "copula")
                        or (
                            u_is_pp
                            and reg.word_in_category(reading.units[cursor].features.get("fold", ""), "plain_have_state")
                        )
                    )
                )
            ):
                cond_resolved.append((u, "verb"))
            elif index == 0 or (prev_u is not None and prev_u.surface in (",", ";")):
                if (
                    "preposition" in u_senses
                    and reg.word_in_category(fold, "conditional_preposition")
                    and not (next_u is not None and next_u.sense() == "complementizer")
                    and not _subordinator_governs_finite_clause(reading, index, reg, pre_map)
                ):
                    cond_resolved.append((u, "preposition"))
                else:
                    cond_resolved.append((u, "conjunction"))
            elif prev_u is not None and prev_u.sense() in ("name", "pronoun", "noun"):
                cond_resolved.append((u, "verb"))
    for u, chosen in cond_resolved:
        reading.record(
            "assign-sense",
            u,
            selected_features(u, chosen),
            "local grammar uniquely licenses this sense",
        )

    # Disambiguate participial prepositions/conjunctions ("considering",
    # "respecting", "failing", "saving") from progressive/gerund verbs
    # ("is considering/respecting/saving", "by saving").
    prep_verb_resolved: list[tuple[Unit, str]] = []
    for index, u in enumerate(reading.units):
        u_senses = u.senses()
        fold = u.features.get("fold", "")
        if (
            len(u_senses) > 1
            and set(u_senses) <= {"preposition", "conjunction", "verb", "noun"}
            and "preposition" in u_senses
            and "verb" in u_senses
            and fold.endswith("ing")
            and reg.verb_lemmas.get(fold, fold) != fold
        ):
            cursor = index - 1
            while cursor >= 0 and reading.units[cursor].sense() in ("adverb", "negator"):
                cursor -= 1
            next_u = reading.units[index + 1] if index + 1 < len(reading.units) else None
            is_cond_or_excl = (
                reg.word_in_category(fold, "conditional_preposition")
                or reg.word_in_category(fold, "exclusion_scope_preposition")
            )
            if (
                "noun" in u_senses
                and cursor >= 0
                and (
                    reading.units[cursor].sense() in ("article", "adjective", "value")
                    or reg.word_in_category(reading.units[cursor].features.get("fold", ""), "possessive_determiner")
                )
            ):
                prep_verb_resolved.append((u, "noun"))
            elif cursor >= 0 and (
                reading.units[cursor].sense() in ("auxiliary", "modal")
                or (
                    reading.units[cursor].sense() == "article"
                    and next_u is not None
                    and "noun" in next_u.senses()
                )
                or (
                    is_cond_or_excl
                    and reading.units[cursor].sense() in ("preposition", "possessive")
                )
                or (
                    reading.units[cursor].sense() == "verb"
                    and (
                        reg.word_in_category(reading.units[cursor].features.get("fold", ""), "copula")
                        or is_cond_or_excl
                    )
                )
                or (
                    "verb" in reading.units[cursor].senses()
                    and (next_u is None or next_u.sense() == "punct")
                )
            ):
                prep_verb_resolved.append((u, "verb"))
            elif "conjunction" in u_senses and (
                (next_u is not None and next_u.sense() == "complementizer")
                or _subordinator_governs_finite_clause(reading, index, reg, pre_map)
                or (
                    index == 0
                    and any(
                        t.sense() == "verb"
                        for t in reading.units[index + 1 : next(
                            (j for j in range(index + 1, len(reading.units)) if reading.units[j].surface == ","),
                            index + 1,
                        )]
                    )
                )
            ):
                prep_verb_resolved.append((u, "conjunction"))
            else:
                prep_verb_resolved.append((u, "preposition"))
    for u, chosen in prep_verb_resolved:
        reading.record(
            "assign-sense",
            u,
            selected_features(u, chosen),
            "local grammar uniquely licenses this sense",
        )

    nominal_list = _nominal_description_list(reading, reg)
    ambiguous = [u for u in reading.units if len(u.senses()) > 1]
    if not ambiguous:
        return reading
    options = []
    resolved: dict[int, str] = {}

    def _emit(choices: list[str], target_u: Unit) -> None:
        options.append(choices)
        if len(choices) == 1:
            resolved[target_u.uid] = choices[0]

    for u in ambiguous:
        senses = u.senses()
        index = reading.units.index(u)
        # A terminal calendar group or weekday following a relative
        # modifier belongs to the preceding predicate ("bought ... last
        # weekend"). A following noun would permit a different attachment.
        for start in (index - 1, index):
            if start < 1 or start + 2 >= len(reading.units):
                continue
            modifier, head, end = reading.units[start:start + 3]
            key = head.features.get("fold", "")
            if (end.sense() == "punct" and "adjective" in modifier.senses()
                    and "noun" in head.senses()
                    and reg.word_in_category(modifier.features.get("fold", ""), "relative_period_attribute")
                    and (reg.attribute_value(key, "weekday_start") is not None
                         or reg.word_in_category(key, "named_weekday"))
                    and any(x.sense() == "verb" for x in reading.units[:start])):
                senses = ["adjective" if u is modifier else "noun"]
                break
        if len(senses) == 1:
            options.append(senses)
            continue
        if "aggregate" in senses and _terminal_aggregate_licenses_aggregate(reading, u, reg):
            options.append(["aggregate"])
            continue
        if (
            "adjective" in senses
            and reg.attrs.get(u.features.get("fold", ""), {}).get("ordinal_index") is not None
            and (
                (index + 1 < len(reading.units) and "noun" in reading.units[index + 1].senses())
                or (
                    index + 2 < len(reading.units)
                    and reading.units[index + 1].sense() == "value"
                    and "noun" in reading.units[index + 2].senses()
                )
            )
        ):
            # Ordinal position modifies the following noun (or count+noun),
            # even when the same spelling also has a duration-unit or adverb sense.
            _emit(["adjective"], u)
            continue
        if ("noun" in senses and index > 0
                and reading.units[index - 1].sense() == "rate"
                and reg.word_in_category(u.features.get("lemma", u.features.get("fold", "")), "duration_measure")
                and (index + 1 == len(reading.units)
                     or "noun" not in reading.units[index + 1].senses())):
            # A terminal denominator is a unit, whereas an ordinal before
            # another noun remains eligible to modify that noun.
            options.append(["noun"])
            continue
        if ("interrogative" in senses and "quantifier" in senses and index == 1
                and reading.units[0].sense() == "interrogative"
                and index + 1 < len(reading.units)
                and reading.units[index + 1].sense() in {"auxiliary", "modal"}):
            # An inverted quantity question has no nominal for the quantifier
            # here: the auxiliary introduces its subject and predicate.
            options.append(["interrogative"])
            continue
        if u.uid in nominal_list:
            options.append(["noun"])
            continue
        if "adverb" in senses and reg.word_in_category(
            u.features.get("lemma", u.features.get("fold", "")),
            "narration_sequence_adverb",
        ):
            index = reading.units.index(u)
            following = reading.units[index + 1:index + 2]
            preceding = reading.units[:index]
            if (
                "adjective" in senses and following
                and (
                    "noun" in following[0].senses()
                    or (
                        following[0].sense() == "value"
                        and index + 2 < len(reading.units)
                        and "noun" in reading.units[index + 2].senses()
                    )
                )
            ):
                options.append(["adjective"])
                continue
            # An introductory sequencing adjunct, set off by punctuation,
            # is not a prenominal adjective. Leave nominal uses to the
            # ordinary adjective arbitration below.
            if (
                following and following[0].sense() == "punct"
                and all(p.sense() in ("conjunction", "adverb", "punct") for p in preceding)
            ):
                options.append(["adverb"])
                continue
            # A sequence marker between a subject and a verb is also an
            # adjunct. A leading marker can precede a pronominal/proper
            # subject, but never steals an adjective from a common noun.
            clause_leading = all(
                p.sense() in ("conjunction", "adverb", "punct") for p in preceding
            )
            if following and (
                (
                    following[0].sense() == "verb"
                    and preceding
                    and preceding[-1].sense() in ("name", "noun", "pronoun")
                )
                or (
                    clause_leading
                    and following[0].sense() in ("name", "pronoun")
                    and index + 2 < len(reading.units)
                    and reading.units[index + 2].sense() == "verb"
                )
            ):
                options.append(["adverb"])
                continue
        if ("adjective" in senses
                and reg.word_in_category(u.features.get("fold", ""), "possessive_emphatic_adjective")):
            # Emphatic possessive modifier ("his own", "Tom's own") is adjectival
            # ONLY immediately after a possessive determiner or possessive clitic;
            # elsewhere ("do Cato, Fia, and Mary own together?") it is a verb.
            if index > 0 and (
                reading.units[index - 1].sense() == "possessive"
                or reg.word_in_category(
                    reading.units[index - 1].features.get("fold", ""),
                    "possessive_determiner",
                )
            ):
                options.append(["adjective"])
                continue
            if "verb" in senses:
                options.append(["verb"])
                continue
        if ("noun" in senses and "adverb" in senses and "adjective" in senses and "preposition" not in senses):
            prev_u = reading.units[index - 1] if index > 0 else None
            next_u = reading.units[index + 1] if index + 1 < len(reading.units) else None
            # Prenominal adjective ("the back door", "north wind", "4 right hand turns").
            if next_u is not None and "noun" in next_u.senses() and not _adposition_licenses_noun(reading, next_u, reg):
                _emit(["adjective"], u)
                continue
            if (
                prev_u is not None
                and (prev_u.sense() == "verb" or resolved.get(prev_u.uid) == "verb")
                and not reg.word_in_category(prev_u.features.get("fold", ""), "copula")
                and (next_u is None or next_u.sense() in ("punct", "conjunction", "preposition", "adverb"))
            ):
                _emit(["adverb"], u)
                continue
            if _nominal_position_licenses_noun(reading, u, reg, resolved):
                _emit(["noun"], u)
                continue
            if (
                next_u is not None
                and next_u.sense() in ("adverb", "preposition", "time")
                and reg.word_in_category(u.features.get("fold", ""), "manner_timing_adverb")
            ):
                _emit(["adverb"], u)
                continue
            if prev_u is not None and (
                prev_u.sense() == "verb"
                and reg.word_in_category(prev_u.features.get("fold", ""), "copula")
            ):
                _emit(["adjective"], u)
                continue
            if (prev_u is not None and prev_u.sense() == "adverb") or any(
                (p.sense() == "verb" or resolved.get(p.uid) == "verb")
                and not reg.word_in_category(p.features.get("fold", ""), "copula")
                for p in reading.units[:index]
            ):
                _emit(["adverb"], u)
                continue
        if (senses == ["noun", "adverb"] or senses == ["adverb", "noun"]):
            if _nominal_position_licenses_noun(reading, u, reg, resolved) or (
                index > 0 and _eff_sense(reading.units[index - 1], resolved) == "preposition"
            ):
                _emit(["noun"], u)
                continue
            if any(
                p.sense() == "verb" or resolved.get(p.uid) == "verb"
                for p in reading.units[:index]
            ):
                _emit(["adverb"], u)
                continue
        if (
            "article" in senses
            and "pronoun" in senses
            and reg.word_in_category(u.features.get("fold", ""), "demonstrative_determiner")
            and index + 1 < len(reading.units)
            and (
                reading.units[index + 1].sense() in ("noun", "adjective")
                or (
                    "noun" in reading.units[index + 1].senses()
                    and index + 2 < len(reading.units)
                    and "noun" in reading.units[index + 2].senses()
                )
            )
        ):
            _emit(["article"], u)
            continue
        if "title" in senses and "verb" in senses:
            next_u = reading.units[index + 1] if index + 1 < len(reading.units) else None
            if next_u is not None and next_u.sense() == "name":
                options.append(["title"])
            else:
                options.append(["verb"])
            continue
        if (
            (senses == ["adjective", "adverb"] or senses == ["adverb", "adjective"])
            and reg.word_in_category(u.features.get("fold", ""), "manner_timing_adverb")
        ):
            prev_u = reading.units[index - 1] if index > 0 else None
            next_u = reading.units[index + 1] if index + 1 < len(reading.units) else None
            if next_u is not None and "noun" in next_u.senses() and not _adposition_licenses_noun(reading, next_u, reg):
                options.append(["adjective"])
                continue
            if prev_u is not None and prev_u.sense() == "verb" and reg.word_in_category(prev_u.features.get("fold", ""), "copula"):
                options.append(["adjective"])
                continue
            if (next_u is not None and next_u.sense() in {"adverb", "preposition", "time", "verb"}) or any(
                p.sense() == "verb"
                and not reg.word_in_category(p.features.get("fold", ""), "copula")
                for p in reading.units[:index]
            ):
                options.append(["adverb"])
                continue
        if (
            (senses == ["adjective", "adverb"] or senses == ["adverb", "adjective"])
            and (
                reg.word_in_category(u.features.get("fold", ""), "daily_frequency_adverb")
                or reg.word_in_category(u.features.get("fold", ""), "periodic_frequency_adverb")
            )
        ):
            next_u = reading.units[index + 1] if index + 1 < len(reading.units) else None
            if (
                (next_u is None or "noun" not in next_u.senses())
                and any(
                    p.sense() == "verb"
                    and not reg.word_in_category(p.features.get("fold", ""), "copula")
                    for p in reading.units[:index]
                )
            ):
                options.append(["adverb"])
                continue
        if "noun" in senses and "verb" in senses and _auxiliary_licenses_bare_verb(reading, u, reg, resolved):
            _emit(["verb"], u)
            continue
        if (
            set(senses) == {"adjective", "verb"}
            and index > 0
            and _eff_sense(reading.units[index - 1], resolved) == "verb"
            and reg.word_in_category(reading.units[index - 1].features.get("fold", ""), "copula")
            and reg.word_in_category(u.features.get("fold", ""), "item_defect_or_spoilage_attribute")
            and not (
                index + 1 < len(reading.units)
                and _eff_sense(reading.units[index + 1], resolved) == "preposition"
            )
        ):
            _emit(["adjective"], u)
            continue
        if (
            "noun" in senses
            and "verb" in senses
            and index > 0
            and _eff_sense(reading.units[index - 1], resolved) == "verb"
            and reg.word_in_category(reading.units[index - 1].features.get("fold", ""), "copula")
            and index + 1 < len(reading.units)
            and _eff_sense(reading.units[index + 1], resolved) == "adjective"
            and not u.features.get("fold", "").endswith("ing")
            and (entry := reg.lexicon.get(u.features.get("fold", ""))) is not None
            and entry.number_for_sense("verb") == "plural"
            and not (entry.verb and entry.verb.past_participle)
        ):
            _emit(["noun"], u)
            continue
        if (
            set(senses) == {"adjective", "noun"}
            and index > 0
            and _eff_sense(reading.units[index - 1], resolved) == "article"
            and index + 1 < len(reading.units)
            and (
                reading.units[index + 1].sense() == "verb"
                or (
                    "verb" in reading.units[index + 1].senses()
                    and _auxiliary_licenses_bare_verb(reading, reading.units[index + 1], reg, resolved)
                )
            )
        ):
            _emit(["noun"], u)
            continue
        if "noun" in senses and "verb" in senses and _relative_marker_licenses_finite_verb(reading, u, reg):
            _emit(["verb"], u)
            continue
        if "noun" in senses and "verb" in senses and _priced_subject_licenses_verb(reading, u, reg):
            _emit(["verb"], u)
            continue
        # Subordinate clause subject before singular copula ('If bleach is used'):
        # a bare/plural verb cannot take a singular copula as its continuation.
        if (
            set(senses) == {"noun", "verb"}
            and index > 0
            and index + 1 < len(reading.units)
            and reading.units[index - 1].sense() == "conjunction"
            and reading.units[index + 1].sense() == "verb"
            and reg.word_in_category(reading.units[index + 1].features.get("fold", ""), "singular_copula")
            and not u.features.get("fold", "").endswith("ing")
        ):
            _emit(["noun"], u)
            continue
        # Attributive tier + wash + cycle nominal chain ('an extra light/heavy wash cycle added').
        if (
            "adjective" in senses
            and reg.word_in_category(u.features.get("fold", ""), "wash_tier_adjective")
            and index > 0
            and index + 2 < len(reading.units)
            and (
                reading.units[index - 1].sense() in ("article", "adjective")
                or "adjective" in reading.units[index - 1].senses()
            )
            and reg.word_in_category(reading.units[index + 1].features.get("fold", ""), "wash_cycle_process_noun")
            and reg.word_in_category(reading.units[index + 2].features.get("fold", ""), "cycle_unit_noun")
        ):
            _emit(["adjective"], u)
            continue
        if (
            "noun" in senses
            and reg.word_in_category(u.features.get("fold", ""), "wash_cycle_process_noun")
            and index > 0
            and index + 1 < len(reading.units)
            and reg.word_in_category(reading.units[index - 1].features.get("fold", ""), "wash_tier_adjective")
            and reg.word_in_category(reading.units[index + 1].features.get("fold", ""), "cycle_unit_noun")
        ):
            _emit(["noun"], u)
            continue
        if (
            "noun" in senses
            and reg.word_in_category(u.features.get("fold", ""), "cycle_unit_noun")
            and index > 0
            and reg.word_in_category(reading.units[index - 1].features.get("fold", ""), "wash_cycle_process_noun")
        ):
            _emit(["noun"], u)
            continue
        if (
            set(senses) == {"adjective", "adverb"}
            and index > 0
            and index + 1 < len(reading.units)
            and reading.units[index - 1].sense() == "article"
            and reg.word_in_category(reading.units[index + 1].features.get("fold", ""), "wash_tier_adjective")
        ):
            _emit(["adjective"], u)
            continue
        # Clause-final 'at first.' / 'at first?' is adverbial, never a bare adjective.
        if (
            set(senses) == {"adjective", "adverb"}
            and index > 0
            and reg.attrs.get(u.features.get("fold", ""), {}).get("ordinal_index") == 1
            and reading.units[index - 1].sense() == "preposition"
            and (
                index + 1 >= len(reading.units)
                or reading.units[index + 1].sense() in ("punct", "conjunction")
            )
        ):
            _emit(["adverb"], u)
            continue
        # Coordinated ordinal sequence ('the second, third, and fourth-year'):
        # an ordinal [adjective, noun] after an article before ',' + ordinal/fraction is adjective.
        if (
            set(senses) == {"adjective", "noun"}
            and index > 0
            and index + 2 < len(reading.units)
            and reading.units[index - 1].sense() == "article"
            and reg.attrs.get(u.features.get("fold", ""), {}).get("ordinal_index") is not None
            and (
                reading.units[index + 1].surface == ","
                or reading.units[index + 1].sense() == "conjunction"
            )
            and (
                reading.units[index + 2].sense() == "fraction"
                or reg.attrs.get(reading.units[index + 2].features.get("fold", ""), {}).get("ordinal_index") is not None
                or reg.attrs.get(reading.units[index + 2].features.get("qualifier", ""), {}).get("ordinal_index") is not None
            )
        ):
            _emit(["adjective"], u)
            continue
        # Clause-final '-ing' [verb, preposition] after a verb ('to start saving.') is a gerund verb.
        if (
            set(senses) == {"verb", "preposition"}
            and u.features.get("fold", "").endswith("ing")
            and index > 0
            and reading.units[index - 1].sense() == "verb"
            and (
                index + 1 >= len(reading.units)
                or reading.units[index + 1].sense() in ("punct", "conjunction")
            )
        ):
            _emit(["verb"], u)
            continue
        if "noun" in senses and "verb" in senses and (
            _infinitive_licenses_count_homograph(reading, u, reg)
            or _universal_subject_licenses_verb(reading, index, reg)
        ):
            _emit(["verb"], u)
            continue
        if (
            "noun" in senses
            and "verb" in senses
            and index > 0
            and index + 1 < len(reading.units)
            and reg.word_in_category(reading.units[index - 1].features.get("fold", ""), "infinitival_marker")
            and (
                reading.units[index + 1].sense() in ("article", "quantifier", "value")
                or reg.word_in_category(reading.units[index + 1].features.get("fold", ""), "possessive_determiner")
            )
            and not u.features.get("fold", "").endswith("ing")
        ):
            from .patterns import is_bare_verb_form

            fold = u.features.get("fold", "")
            if is_bare_verb_form(fold, reg.verb_lemmas.get(fold, fold)):
                _emit(["verb"], u)
                continue
        if (
            "noun" in senses
            and "verb" in senses
            and index > 0
            and index + 1 < len(reading.units)
            and reg.word_in_category(reading.units[index - 1].features.get("fold", ""), "bare_infinitive_governor")
            and (
                reading.units[index + 1].sense() in ("article", "noun", "pronoun", "name")
                or reg.word_in_category(reading.units[index + 1].features.get("fold", ""), "possessive_determiner")
            )
        ):
            from .patterns import is_bare_verb_form

            fold = u.features.get("fold", "")
            if is_bare_verb_form(fold, reg.verb_lemmas.get(fold, fold)):
                _emit(["verb"], u)
                continue
        if (
            "noun" in senses
            and "verb" in senses
            and index >= 2
            and reading.units[index - 1].sense() == "conjunction"
            and reading.units[index - 2].sense() in ("verb", "adverb")
            and u.features.get("fold", "") in reg.singular_to_plural
            and reg.verb_lemmas.get(u.features.get("fold", ""), u.features.get("fold", "")) != u.features.get("fold", "")
            and not u.features.get("fold", "").endswith(("s", "ing"))
        ):
            _emit(["verb"], u)
            continue
        # Clause-initial plural noun / 3sg-verb homograph ("Doctors generally
        # visit parks on Wednesdays."), or one immediately preceding a plural
        # copula ("and boxes are removed"): English finite clauses never begin
        # with a 3sg -s verb and a 3sg verb never directly precedes 'are'/'were'.
        if (
            set(senses) == {"noun", "verb"}
            and (
                index == 0
                or reading.units[index - 1].sense() == "complementizer"
                or (
                    index + 1 < len(reading.units)
                    and reading.units[index + 1].sense() == "verb"
                    and reg.word_in_category(
                        reading.units[index + 1].features.get("fold", ""),
                        "plural_copula",
                    )
                )
            )
            and u.features.get("fold", "") in reg.plural_to_singular
            and (u_e := reg.lexicon.get(u.features.get("fold", ""))) is not None
            and u_e.number_for_sense("verb") == "singular"
        ):
            _emit(["noun"], u)
            continue
        # Clause-final bare price verb in an auxiliary-fronted cost question
        # ("How much did Bob's fruit drink cost?", "How much did Nora's candy
        # bar cost?"): the question-final bare price verb is the main verb, and
        # an adjacent preceding [noun, verb] after a nominal modifier is the
        # compound's noun head.
        if (
            set(senses) == {"noun", "verb"}
            and index > 0
            and any(prev.sense() == "auxiliary" for prev in reading.units[:index])
        ):
            from .patterns import is_bare_verb_form

            u_fold = u.features.get("fold", "")
            u_vlemma = reg.verb_lemmas.get(u_fold, u_fold)
            prev_u = reading.units[index - 1]
            next_u = reading.units[index + 1] if index + 1 < len(reading.units) else None
            if (
                next_u is not None
                and next_u.surface == "?"
                and "noun" in prev_u.senses()
                and reg.word_in_category(u_fold, "price_verb")
                and is_bare_verb_form(u_fold, u_vlemma)
            ):
                _emit(["verb"], u)
                continue
            if (
                next_u is not None
                and index + 2 < len(reading.units)
                and reading.units[index + 2].surface == "?"
                and _eff_sense(prev_u, resolved) == "noun"
                and "verb" in next_u.senses()
                and reg.word_in_category(next_u.features.get("fold", ""), "price_verb")
                and is_bare_verb_form(
                    next_u.features.get("fold", ""),
                    reg.verb_lemmas.get(next_u.features.get("fold", ""), next_u.features.get("fold", "")),
                )
            ):
                _emit(["noun"], u)
                continue
        # Label-distinguished noun ("Box A", "Jar B") and predicate nominal
        # after a copula ("10% of the brine is salt.", "This month is March.").
        if "noun" in senses and "verb" in senses:
            from .patterns import is_past_participle_form

            u_fold = u.features.get("fold", "")
            u_vlemma = reg.verb_lemmas.get(u_fold, u_fold)
            prev_u = reading.units[index - 1] if index > 0 else None
            next_u = reading.units[index + 1] if index + 1 < len(reading.units) else None
            if (
                next_u is not None
                and len(next_u.words) == 1
                and len(next_u.surface) == 1
                and next_u.surface.isupper()
                and next_u.surface.isalpha()
                and (
                    next_u.sense() == "article"
                    or (next_u.sense() is None and next_u.features.get("unknown"))
                )
            ):
                _emit(["noun"], u)
                continue
            if (
                set(senses) == {"noun", "verb"}
                and prev_u is not None
                and not is_past_participle_form(u_fold, u_vlemma, reg)
                and not u_fold.endswith("ing")
                and (next_u is None or next_u.sense() in ("punct", "conjunction", "preposition"))
            ):
                cop_cursor = index - 1
                while cop_cursor >= 0 and (
                    _eff_sense(reading.units[cop_cursor], resolved) in ("negator", "adverb", "adjective")
                ):
                    cop_cursor -= 1
                if (
                    cop_cursor >= 0
                    and reading.units[cop_cursor].sense() == "verb"
                    and reg.word_in_category(reading.units[cop_cursor].features.get("fold", ""), "copula")
                ):
                    _emit(["noun"], u)
                    continue
        # Finite verb after non-possessive subject pronoun, clause-start proper
        # name, coordinated verb/object, appositive comma pair, passive copula
        # past participle, or perception-causative bare-infinitive complement.
        if "noun" in senses and "verb" in senses and not u.surface[:1].isupper():
            from .patterns import is_bare_verb_form, is_finite_verb_form, is_past_participle_form

            u_fold = u.features.get("fold", "")
            u_vlemma = reg.verb_lemmas.get(u_fold, u_fold)
            u_entry = reg.lexicon.get(u_fold)
            u_vnum = u_entry.number_for_sense("verb") if u_entry is not None else None
            prev_u = reading.units[index - 1] if index > 0 else None
            next_u = reading.units[index + 1] if index + 1 < len(reading.units) else None
            # 1. Passive copula + invariable past participle that is also a
            #    singular count noun ("were cut into 10 slices", "was hit by").
            if (
                set(senses) == {"noun", "verb"}
                and u_fold in reg.singular_to_plural
                and is_past_participle_form(u_fold, u_vlemma, reg)
                and index > 0
            ):
                cop_idx = index - 1
                while cop_idx >= 0 and reading.units[cop_idx].sense() in ("adverb", "negator"):
                    cop_idx -= 1
                if (
                    cop_idx >= 0
                    and reading.units[cop_idx].sense() == "verb"
                    and reg.word_in_category(reading.units[cop_idx].features.get("fold", ""), "copula")
                ):
                    _emit(["verb"], u)
                    continue
            # 1b. Reduced-relative invariable past participle modifying an
            #     immediately preceding noun before a preposition ("rolls cut
            #     into 8 pieces", "apple cakes cut into 8 pieces").
            if (
                set(senses) == {"noun", "verb"}
                and u_fold in reg.singular_to_plural
                and is_past_participle_form(u_fold, u_vlemma, reg)
                and prev_u is not None
                and (
                    _eff_sense(prev_u, resolved) == "noun"
                    or (
                        "noun" in prev_u.senses()
                        and (
                            prev_u.features.get("fold", "") in reg.plural_to_singular
                            or _nominal_position_licenses_noun(reading, prev_u, reg, resolved)
                        )
                    )
                )
                and next_u is not None
                and next_u.sense() == "preposition"
            ):
                _emit(["verb"], u)
                continue
            # 1b2. Invariable past-tense verb after a singular name/pronoun
            #      before a bare noun/plural-verb object ("Nora cut paper.").
            if (
                set(senses) == {"noun", "verb"}
                and u_fold in reg.singular_to_plural
                and is_past_participle_form(u_fold, u_vlemma, reg)
                and prev_u is not None
                and _eff_sense(prev_u, resolved) in ("name", "pronoun")
                and prev_u.features.get("number") != "plural"
                and next_u is not None
                and "noun" in next_u.senses()
                and (
                    (ne := reg.lexicon.get(next_u.features.get("fold", ""))) is not None
                    and ne.number_for_sense("verb") == "plural"
                )
            ):
                _emit(["verb"], u)
                continue
            # 1c. Wh-question nominal head immediately before an inverted
            #     auxiliary ("What percentage discount does Nora get?",
            #     "How many months of baking experience do they have?",
            #     "How many pens and pencils does Mary have?",
            #     "How many more pins than buttons does Mira have?",
            #     "At which place did Mira buy 4 books?").
            if (
                next_u is not None
                and next_u.sense() == "auxiliary"
                and reading.units[0].sense() in ("interrogative", "preposition")
                and prev_u is not None
                and (
                    _eff_sense(prev_u, resolved) in ("noun", "adjective", "interrogative", "wh_which", "particle")
                    or (
                        _eff_sense(prev_u, resolved) == "conjunction"
                        and index >= 2
                        and "noun" in reading.units[index - 2].senses()
                    )
                    or (
                        "verb" in prev_u.senses()
                        and prev_u.features.get("fold", "").endswith("ing")
                    )
                )
            ):
                _emit(["noun"], u)
                continue
            # 1d. Sentence-initial participial modifier + plural noun head
            #     ("Growing plants produce seeds.").
            if (
                index == 1
                and prev_u is not None
                and prev_u.sense() == "verb"
                and prev_u.features.get("fold", "").endswith("ing")
                and u_fold in reg.plural_to_singular
                and next_u is not None
                and "verb" in next_u.senses()
            ):
                _emit(["noun"], u)
                continue
            # 1e. Compound-head noun immediately before an unambiguous finite verb
            #     ("Sunset Ridge farm has...", "evening staff have...").
            #     Do not swallow a relative-clause verb ("that Alice studies have...").
            if (
                set(senses) == {"noun", "verb"}
                and prev_u is not None
                and _eff_sense(prev_u, resolved) in ("name", "noun", "adjective")
                and not (index >= 2 and reading.units[index - 2].sense() == "complementizer")
                and next_u is not None
                and next_u.sense() == "verb"
                and not reg.word_in_category(u_fold, "bare_infinitive_governor")
            ):
                _emit(["noun"], u)
                continue
            # 1e2. Mid-clause determined NP with an unknown prenominal modifier
            #      and a bare-verb/singular-noun head before a boundary
            #      ("visits the coastal archive.", "in a wooden crate.").
            if (
                set(senses) == {"noun", "verb"}
                and u_vnum == "plural"
                and index >= 3
                and prev_u is not None
                and not prev_u.senses()
                and reading.units[index - 2].sense() == "article"
                and (
                    next_u is None
                    or next_u.sense() in ("punct", "preposition", "conjunction")
                )
            ):
                _emit(["noun"], u)
                continue
            # 1f. Fraction subject + bare plural verb ("30% play tennis.",
            #     "10% play both.", "A quarter play tennis.").
            if (
                is_bare_verb_form(u_fold, u_vlemma)
                and u_vnum == "plural"
                and prev_u is not None
                and prev_u.sense() == "fraction"
                and (
                    index == 1
                    or (index == 2 and reading.units[0].sense() == "article")
                    or reading.units[index - 2].sense() in ("punct", "conjunction")
                )
                and next_u is not None
                and (
                    next_u.sense() in ("noun", "quantifier", "article", "preposition", "adverb")
                    or "noun" in next_u.senses()
                )
            ):
                _emit(["verb"], u)
                continue
            # 2. Non-possessive subject pronoun (+ optional adverbs) + agreeing
            #    finite verb ("He paints pictures", "She walks and runs.",
            #    "She also washes windows and paints gates.").
            subj_idx = index - 1
            while subj_idx >= 0 and reading.units[subj_idx].sense() == "adverb":
                subj_idx -= 1
            subj_u = reading.units[subj_idx] if subj_idx >= 0 else None
            if (
                subj_u is not None
                and subj_u.sense() == "pronoun"
                and not reg.word_in_category(subj_u.features.get("fold", ""), "possessive_determiner")
                and not reg.word_in_category(subj_u.features.get("fold", ""), "animate_object_pronoun")
                and not reg.word_in_category(subj_u.features.get("fold", ""), "determiner_relative_pronoun")
                and not reg.word_in_category(subj_u.features.get("fold", ""), "second_person_pronoun")
                and is_finite_verb_form(u_fold, u_vlemma, reg)
                and (u_vnum is None or subj_u.features.get("number") == u_vnum)
                and (next_u is None or next_u.sense() != "verb")
            ):
                _emit(["verb"], u)
                continue
            # 3. Proper name + lowercase 3sg verb ("Roque walks to",
            #    "plants Dena covers.", "bonsais her captain Mary covers.").
            if (
                prev_u is not None
                and prev_u.sense() == "name"
                and u_vnum == "singular"
                and (
                    index == 1
                    or reading.units[index - 2].sense() in ("punct", "conjunction", "complementizer")
                    or (next_u is None or next_u.sense() in ("punct", "conjunction", "preposition", "adverb"))
                )
            ):
                _emit(["verb"], u)
                continue
            # 3b. Nominal subject + agreeing attitude or object-control verb
            #     before a clausal `that`-complement or `<NP> to <verb>`
            #     ("The officials counter that...", "The clerks delegate Tom to buy...").
            if (
                prev_u is not None
                and prev_u.sense() in ("name", "pronoun", "noun")
                and not reg.word_in_category(prev_u.features.get("fold", ""), "possessive_determiner")
                and is_finite_verb_form(u_fold, u_vlemma, reg)
                and (
                    u_vnum is None
                    or prev_u.features.get("number") is None
                    or prev_u.features.get("number") == u_vnum
                )
                and next_u is not None
            ):
                if (
                    next_u.sense() == "complementizer"
                    and reg.word_in_category(u_vlemma, "clausal_attitude_verb")
                ):
                    _emit(["verb"], u)
                    continue
                if (
                    reg.word_in_category(u_vlemma, "object_control_nonactual_verb")
                    and next_u.sense() in ("name", "pronoun", "noun", "article")
                    and any(
                        reg.word_in_category(reading.units[k].features.get("fold", ""), "infinitival_marker")
                        and k + 1 < len(reading.units)
                        and "verb" in reading.units[k + 1].senses()
                        for k in range(index + 2, min(len(reading.units), index + 5))
                    )
                ):
                    _emit(["verb"], u)
                    continue
            # 3c. Parallel coordinated partitive head ("cups of water and cups
            #     of flour", "cups of water, cups of flour, and teaspoons of salt"):
            #     must resolve to noun before #4c/#5 can hijack it as a 3sg verb.
            if (
                index >= 3
                and set(senses) == {"noun", "verb"}
                and prev_u is not None
                and (_eff_sense(prev_u, resolved) == "conjunction" or prev_u.surface == ",")
                and next_u is not None
                and _eff_sense(next_u, resolved) == "preposition"
                and reg.word_in_category(next_u.features.get("fold", ""), "partitive")
                and index + 2 < len(reading.units)
                and "noun" in reading.units[index + 2].senses()
                and any(
                    _eff_sense(reading.units[k], resolved) == "preposition"
                    and reg.word_in_category(reading.units[k].features.get("fold", ""), "partitive")
                    and k > 0
                    and "noun" in reading.units[k - 1].senses()
                    for k in range(index - 1)
                )
            ):
                _emit(["noun"], u)
                continue
            # 4. Coordinated finite verb ("She walks and runs.", "and rides his bike",
            #    "watching his daughters play and practice").
            if (
                prev_u is not None
                and prev_u.sense() == "conjunction"
                and is_finite_verb_form(u_fold, u_vlemma, reg)
            ):
                # 4a. Direct object starter immediately after coordinated verb.
                if next_u is not None and (
                    next_u.sense() in ("article", "value")
                    or "value" in next_u.features
                    or reg.word_in_category(next_u.features.get("fold", ""), "possessive_determiner")
                    or reg.word_in_category(next_u.features.get("fold", ""), "animate_object_pronoun")
                ):
                    _emit(["verb"], u)
                    continue
                # 4b. Bare coordinated verbs sharing subject agreement or bare
                #     infinitive governor ("She walks and runs.", "play and practice").
                if index >= 2 and "verb" in reading.units[index - 2].senses():
                    left_v = reading.units[index - 2]
                    left_entry = reg.lexicon.get(left_v.features.get("fold", ""))
                    left_vnum = left_entry.number_for_sense("verb") if left_entry is not None else None
                    if (
                        (
                            left_v.sense() == "verb"
                            or resolved.get(left_v.uid) == "verb"
                            or (index >= 3 and reading.units[index - 3].sense() in ("name", "pronoun"))
                        )
                        and (u_vnum is None or left_vnum is None or left_vnum == u_vnum)
                        and (next_u is None or next_u.sense() in ("punct", "preposition", "adverb", "aggregate"))
                    ):
                        _emit(["verb"], u)
                        continue
                # 4c. Coordinated 3sg verb before a preposition following a
                #     non-plural noun/adjunct and an earlier agreeing verb
                #     ("Mira rides her bike ... a week and walks to ...").
                if (
                    u_vnum == "singular"
                    and index >= 2
                    and reading.units[index - 2].features.get("number") != "plural"
                    and next_u is not None
                    and next_u.sense() == "preposition"
                    and any(
                        (p.sense() == "verb" or resolved.get(p.uid) == "verb")
                        and (pe := reg.lexicon.get(p.features.get("fold", ""))) is not None
                        and pe.number_for_sense("verb") in (None, "singular")
                        for p in reading.units[:index - 1]
                    )
                ):
                    _emit(["verb"], u)
                    continue
            # 5. Parenthetical appositive before clause's sole 3sg finite verb
            #    ("The file, 90 megabytes in size, downloads at ...").
            if (
                prev_u is not None
                and prev_u.surface == ","
                and u_vnum == "singular"
                and index >= 4
                and not any(p.sense() == "verb" or resolved.get(p.uid) == "verb" for p in reading.units[:index])
                and next_u is not None
                and (
                    next_u.sense() in ("preposition", "article", "value", "adverb")
                    or "value" in next_u.features
                )
            ):
                open_comma = next(
                    (j for j in range(index - 2, 0, -1) if reading.units[j].surface == ","),
                    -1,
                )
                if (
                    open_comma > 0
                    and reading.units[open_comma - 1].sense() in ("noun", "name")
                    and reading.units[open_comma - 1].features.get("number") != "plural"
                ):
                    _emit(["verb"], u)
                    continue
            # 6. Perception/causative bare-infinitive complement after object NP
            #    ("watching his daughters play and practice").
            if (
                is_bare_verb_form(u_fold, u_vlemma)
                and prev_u is not None
                and prev_u.sense() in ("noun", "name", "pronoun")
                and not reg.word_in_category(prev_u.features.get("fold", ""), "possessive_determiner")
            ):
                scan = index - 2
                while scan >= 0 and (
                    reading.units[scan].sense() in ("article", "adjective", "noun")
                    or reg.word_in_category(reading.units[scan].features.get("fold", ""), "possessive_determiner")
                ):
                    scan -= 1
                if (
                    scan >= 0
                    and (reading.units[scan].sense() == "verb" or resolved.get(reading.units[scan].uid) == "verb")
                    and reg.word_in_category(
                        reading.units[scan].features.get("lemma", ""),
                        "perception_causative_verb",
                    )
                ):
                    _emit(["verb"], u)
                    continue
            # 7. Partitive plural subject + bare plural verb at clause start
            #    ("6 of the goats stay in their own cage", "26 of the blowfish stay").
            if (
                is_bare_verb_form(u_fold, u_vlemma)
                and u_vnum == "plural"
                and index >= 4
                and prev_u is not None
                and prev_u.sense() == "noun"
                and reading.units[index - 2].sense() == "article"
                and reading.units[index - 3].sense() == "preposition"
                and reg.word_in_category(reading.units[index - 3].features.get("fold", ""), "partitive")
                and (
                    reading.units[index - 4].sense() in ("value", "fraction", "quantifier")
                )
                and not any(p.sense() == "verb" or resolved.get(p.uid) == "verb" for p in reading.units[:index - 4])
                and (
                    prev_u.features.get("number") == "plural"
                    or (
                        reading.units[index - 4].sense() == "value"
                        and reading.units[index - 4].features.get("value") != 1
                    )
                )
                and (next_u is None or next_u.sense() in ("preposition", "article", "value", "adverb", "punct"))
            ):
                _emit(["verb"], u)
                continue
            # 8. Plural noun subject (+ optional adverb) + bare plural verb when
            #    no finite verb has yet appeared in the current clause
            #    ("The planks cover twice...", "All artists often visit parks.",
            #    "Is it true that all artists often visit parks?",
            #    "Nora's three students study writing...", "Growing plants produce seeds.").
            clause_start = max(
                (j + 1 for j in range(index) if reading.units[j].sense() == "complementizer"),
                default=0,
            )
            subj_idx = index - 1
            while subj_idx >= clause_start and _eff_sense(reading.units[subj_idx], resolved) in ("adverb", "negator"):
                subj_idx -= 1
            subj_u = reading.units[subj_idx] if subj_idx >= clause_start else None
            if (
                is_bare_verb_form(u_fold, u_vlemma)
                and u_vnum == "plural"
                and subj_u is not None
                and _eff_sense(subj_u, resolved) == "noun"
                and (
                    subj_u.features.get("number") == "plural"
                    or subj_u.features.get("fold", "") in reg.plural_to_singular
                )
                and not any(
                    (p.sense() == "verb" or resolved.get(p.uid) == "verb")
                    and not (
                        j == clause_start
                        and p.features.get("fold", "").endswith("ing")
                    )
                    for j, p in enumerate(reading.units[clause_start:index], start=clause_start)
                )
                and next_u is not None
                and (
                    next_u.sense() in ("multiplier", "preposition", "article", "value", "adverb", "fraction", "noun")
                    or "value" in next_u.features
                    or (
                        "noun" in next_u.senses()
                        and (
                            next_u.features.get("fold", "").endswith("ing")
                            or next_u.features.get("fold", "") in reg.plural_to_singular
                        )
                    )
                )
            ):
                _emit(["verb"], u)
                continue
            # 8b. Singular name or quantified/determined noun subject (+ optional
            #     adjective/adverb/negator) + 3sg finite verb before a plural noun
            #     object when no finite verb has yet appeared in the current clause
            #     ("Every artist often visits parks.", "Is it true that a typical
            #     artist visits parks?", "Is it true that Aven never visits parks?").
            if (
                u_vnum == "singular"
                and subj_u is not None
                and not any(
                    p.sense() == "verb" or resolved.get(p.uid) == "verb"
                    for p in reading.units[clause_start:index]
                )
                and next_u is not None
                and "noun" in next_u.senses()
                and next_u.features.get("fold", "") in reg.plural_to_singular
            ):
                is_sg_subject = False
                if _eff_sense(subj_u, resolved) == "name" and subj_u.features.get("number") != "plural":
                    is_sg_subject = True
                elif _eff_sense(subj_u, resolved) == "noun" and subj_u.features.get("number") != "plural":
                    det_idx = subj_idx - 1
                    while det_idx >= clause_start and _eff_sense(reading.units[det_idx], resolved) == "adjective":
                        det_idx -= 1
                    if det_idx >= clause_start and (
                        _eff_sense(reading.units[det_idx], resolved) in ("article", "quantifier")
                        or reg.word_in_category(reading.units[det_idx].features.get("fold", ""), "possessive_determiner")
                    ):
                        is_sg_subject = True
                if is_sg_subject:
                    _emit(["verb"], u)
                    continue
            # 9. PP-postmodified singular subject + 3sg verb before a
            #    preposition ("A file of 120 megabytes downloads at...",
            #    "A file of 120 megabytes, downloads at...").
            left_subj_tail = prev_u
            if left_subj_tail is not None and left_subj_tail.surface == "," and index >= 2:
                left_subj_tail = reading.units[index - 2]
            if (
                u_vnum == "singular"
                and left_subj_tail is not None
                and _eff_sense(left_subj_tail, resolved) == "noun"
                and next_u is not None
                and next_u.sense() == "preposition"
                and not any(p.sense() == "verb" or resolved.get(p.uid) == "verb" for p in reading.units[:index])
                and any(p.sense() == "preposition" for p in reading.units[:index])
                and any(
                    _eff_sense(p, resolved) == "noun" and p.features.get("number") != "plural"
                    for p in reading.units[:index]
                )
            ):
                _emit(["verb"], u)
                continue
            # 9b. Determined singular noun subject + sole 3sg finite verb
            #     ("After the second turn the car drives further.").
            if (
                u_vnum == "singular"
                and prev_u is not None
                and _eff_sense(prev_u, resolved) == "noun"
                and prev_u.features.get("number") != "plural"
                and index >= 2
                and (
                    reading.units[index - 2].sense() == "article"
                    or reg.word_in_category(reading.units[index - 2].features.get("fold", ""), "possessive_determiner")
                )
                and not any(
                    p.sense() == "verb" or resolved.get(p.uid) == "verb"
                    for p in reading.units[:index]
                )
                and not any(
                    p.sense() == "verb" or "verb" in p.senses()
                    for p in reading.units[index + 1:]
                )
                and (
                    next_u is None
                    or next_u.sense() in ("preposition", "adverb", "article", "value", "punct")
                    or "adverb" in next_u.senses()
                    or "comparative" in next_u.senses()
                )
            ):
                _emit(["verb"], u)
                continue
            # 9c. Singular noun subject + 3sg verb before a multiplier or fraction
            #     ("each following tornado causes double the number of...",
            #      "each following storm causes 25% more houses to collapse.").
            if (
                u_vnum == "singular"
                and prev_u is not None
                and _eff_sense(prev_u, resolved) == "noun"
                and prev_u.features.get("number") != "plural"
                and next_u is not None
                and next_u.sense() in ("multiplier", "fraction")
            ):
                _emit(["verb"], u)
                continue
        if "verb" in senses and _governed_participle_licenses_verb(
            reading, u, reg
        ):
            _emit(["verb"], u)
            continue
        if (
            "preposition" in senses
            and "verb" in senses
            and u.features.get("fold", "").endswith("ing")
            and reg.verb_lemmas.get(u.features.get("fold", ""), u.features.get("fold", "")) != u.features.get("fold", "")
        ):
            # An -ing participle that also carries a preposition sense
            # ("following", "failing") only acts as a verb when governed by a
            # copula, continuation verb, or temporal marker above; elsewhere
            # keep its prepositional/adjectival senses unobstructed.
            senses = [s for s in senses if s != "verb"]
            prev_u = reading.units[index - 1] if index > 0 else None
            next_u = reading.units[index + 1] if index + 1 < len(reading.units) else None
            if (
                "preposition" in senses
                and reg.word_in_category(u.features.get("fold", ""), "following_time_modifier")
                and prev_u is not None
                and prev_u.sense() in ("article", "quantifier")
                and next_u is not None
                and "noun" in next_u.senses()
            ):
                _emit(["preposition"], u)
                continue
            if len(senses) == 1:
                options.append(senses)
                continue
        if "verb" in senses and "noun" not in senses:
            # A verb cannot immediately follow an article or quantifier ("the
            # remaining took...", "the following :", "each following storm",
            # "the opened box"), nor stand between a cardinal count and its
            # head noun ("4 remaining shells"). Filter out the verbal candidate
            # so the remaining nominal-modifier / preposition sense(s) stay
            # intact.
            prev_u = reading.units[index - 1] if index > 0 else None
            next_u = reading.units[index + 1] if index + 1 < len(reading.units) else None
            if prev_u is not None and (
                prev_u.sense() in ("article", "quantifier")
                or (
                    prev_u.sense() == "value"
                    and next_u is not None
                    and "noun" in next_u.senses()
                )
            ):
                senses = [s for s in senses if s != "verb"]
                if (
                    "adjective" in senses
                    and "preposition" in senses
                    and next_u is not None
                    and "noun" in next_u.senses()
                ):
                    _emit(["adjective"], u)
                    continue
                if len(senses) == 1:
                    _emit(senses, u)
                    continue
            elif (
                set(senses) == {"adjective", "verb"}
                and next_u is not None
                and "noun" in next_u.senses()
                and (
                    prev_u is None
                    or prev_u.sense() != "preposition"
                    or reg.word_in_category(prev_u.features.get("fold", ""), "partitive")
                    or (
                        prev_u.sense() == "preposition"
                        and not u.features.get("fold", "").endswith("ing")
                    )
                )
            ):
                from .patterns import is_past_participle_form

                fold = u.features.get("fold", "")
                lemma = reg.verb_lemmas.get(fold, fold)
                if fold.endswith("ing") and lemma != fold:
                    _emit(["adjective"], u)
                    continue
                if (
                    prev_u is not None
                    and is_past_participle_form(fold, lemma, reg)
                    and (
                        reg.word_in_category(prev_u.features.get("fold", ""), "adnominal_quantity_word")
                        or prev_u.sense() == "preposition"
                    )
                ):
                    _emit(["adjective"], u)
                    continue
            if set(senses) == {"adjective", "verb"}:
                from .patterns import is_bare_verb_form, is_past_participle_form

                fold = u.features.get("fold", "")
                lemma = reg.verb_lemmas.get(fold, fold)
                # Sentence-initial conditional adjective ('Absent rain, Tom
                # buys 5 apples.') is adjectival/prepositional, never imperative.
                if index == 0 and reg.word_in_category(fold, "conditional_adjective"):
                    _emit(["adjective"], u)
                    continue
                # Copula + [negator/adverb] + past-participle [adjective, verb]
                # + partitive 'of' ('they are not scared of birds') is always
                # predicative adjective (English passives take 'by', not 'of').
                if (
                    is_past_participle_form(fold, lemma, reg)
                    and next_u is not None
                    and next_u.sense() == "preposition"
                    and reg.word_in_category(next_u.features.get("fold", ""), "partitive")
                ):
                    cursor_pp = index - 1
                    while cursor_pp >= 0 and (
                        reading.units[cursor_pp].sense() in ("adverb", "negator")
                        or "adverb" in reading.units[cursor_pp].senses()
                    ):
                        cursor_pp -= 1
                    if cursor_pp >= 0 and reading.units[cursor_pp].sense() == "verb" and (
                        reg.word_in_category(reading.units[cursor_pp].features.get("fold", ""), "copula")
                        or reg.word_in_category(
                            reading.units[cursor_pp].features.get("lemma", ""),
                            "predicative_linking_verb",
                        )
                    ):
                        _emit(["adjective"], u)
                        continue
                # Copula + nominal modifier + past-participle [adjective, verb]
                # at clause end ('24 cookies are mint flavored.').
                if (
                    is_past_participle_form(fold, lemma, reg)
                    and (next_u is None or next_u.sense() in ("punct", "conjunction"))
                    and prev_u is not None
                    and "noun" in prev_u.senses()
                    and index >= 2
                ):
                    cursor_mod = index - 2
                    while cursor_mod >= 0 and (
                        reading.units[cursor_mod].sense() in ("adverb", "negator")
                        or "adverb" in reading.units[cursor_mod].senses()
                    ):
                        cursor_mod -= 1
                    if cursor_mod >= 0 and reading.units[cursor_mod].sense() == "verb" and (
                        reg.word_in_category(reading.units[cursor_mod].features.get("fold", ""), "copula")
                        or reg.word_in_category(
                            reading.units[cursor_mod].features.get("lemma", ""),
                            "predicative_linking_verb",
                        )
                    ):
                        _emit(["adjective"], u)
                        continue
                # A finite predicate between a personal subject and a
                # possessive noun phrase cannot be an attributive adjective.
                if (prev_u and reg.unit_in_category(prev_u, "clause_subject_personal_pronoun")
                        and next_u and reg.unit_in_category(next_u, "possessive_determiner")
                        and index + 2 < len(reading.units) and "noun" in reading.units[index+2].senses()
                        and is_past_participle_form(fold, lemma, reg)
                        and reg.unit_in_category(u, "transitive_decrease")):
                    _emit(["verb"], u)
                    continue
                if _auxiliary_licenses_bare_verb(reading, u, reg) or (
                    prev_u is not None
                    and reg.word_in_category(prev_u.features.get("lemma", ""), "infinitival_marker")
                    and is_bare_verb_form(fold, lemma)
                ):
                    _emit(["verb"], u)
                    continue
                if is_bare_verb_form(fold, lemma) and (
                    (
                        next_u is not None
                        and (
                            next_u.sense() in ("article", "pronoun")
                            and not (
                                next_u.sense() == "pronoun"
                                and not reg.word_in_category(next_u.features.get("fold", ""), "possessive_determiner")
                                and not reg.word_in_category(next_u.features.get("fold", ""), "animate_object_pronoun")
                            )
                        )
                    )
                    or (
                        next_u is not None
                        and next_u.sense() == "value"
                        and (index + 2 >= len(reading.units) or "noun" not in reading.units[index + 2].senses())
                    )
                    or (
                        prev_u is not None
                        and prev_u.sense() == "pronoun"
                        and not reg.word_in_category(prev_u.features.get("fold", ""), "possessive_determiner")
                        and not reg.word_in_category(prev_u.features.get("fold", ""), "animate_object_pronoun")
                        and not reg.word_in_category(prev_u.features.get("fold", ""), "determiner_relative_pronoun")
                    )
                ):
                    _emit(["verb"], u)
                    continue
                if (
                    is_bare_verb_form(fold, lemma)
                    and not is_past_participle_form(fold, lemma, reg)
                    and next_u is not None
                    and "noun" in next_u.senses()
                    and prev_u is not None
                    and (
                        prev_u.sense() in ("preposition", "adjective", "punct", "conjunction")
                        or reg.word_in_category(prev_u.features.get("fold", ""), "possessive_determiner")
                        or (
                            (prev_u.sense() == "verb" or resolved.get(prev_u.uid) == "verb")
                            and not reg.word_in_category(prev_u.features.get("lemma", ""), "bare_infinitive_governor")
                            and not reg.word_in_category(prev_u.features.get("lemma", ""), "perception_causative_verb")
                        )
                    )
                ):
                    _emit(["adjective"], u)
                    continue
                # A bare non-participle verb/adjective homograph ("clean",
                # "complete", "separate"), a participle carrying a declared
                # adjectival property category at a clause boundary ("6 are
                # bent,", "Was the star hidden?"), or a stative past-participle
                # adjective before a goal preposition ("are connected to X")
                # following a copula is predicative adjective rather than a
                # bare or passive verb complement.
                has_adj_cat = any(
                    reg.root_sense(cat) == "adjective"
                    for cat in reg.word_categories.get(fold, ())
                )
                has_verb_cat = any(
                    reg.root_sense(cat) == "verb"
                    for cat in reg.word_categories.get(fold, ())
                )
                at_clause_end = next_u is None or next_u.sense() in ("punct", "conjunction")
                is_pp = is_past_participle_form(fold, lemma, reg)
                stative_goal_pp = (
                    is_pp
                    and not has_verb_cat
                    and next_u is not None
                    and next_u.sense() == "preposition"
                    and reg.word_in_category(next_u.features.get("fold", ""), "locative_goal_preposition")
                )
                if (
                    (is_bare_verb_form(fold, lemma) and not is_pp)
                    or (has_adj_cat and at_clause_end)
                    or (
                        is_pp
                        and at_clause_end
                        and prev_u is not None
                        and (prev_u.sense() == "adverb" or "adverb" in prev_u.senses())
                    )
                    or stative_goal_pp
                ):
                    cursor = index - 1
                    while cursor >= 0 and (
                        reading.units[cursor].sense() in ("adverb", "negator")
                        or "adverb" in reading.units[cursor].senses()
                        or reg.word_in_category(reading.units[cursor].features.get("fold", ""), "either_marker")
                    ):
                        cursor -= 1
                    inverted_copula = (
                        has_adj_cat
                        and at_clause_end
                        and is_pp
                        and index > 0
                        and reading.units[0].sense() == "verb"
                        and reg.word_in_category(reading.units[0].features.get("fold", ""), "copula")
                        and not any(
                            mid.sense() == "verb" for mid in reading.units[1:index]
                        )
                    )
                    if (
                        (
                            cursor >= 0
                            and reading.units[cursor].sense() == "verb"
                            and (
                                reg.word_in_category(reading.units[cursor].features.get("fold", ""), "copula")
                                or reg.word_in_category(
                                    reading.units[cursor].features.get("lemma", ""),
                                    "predicative_linking_verb",
                                )
                            )
                        )
                        or inverted_copula
                    ):
                        _emit(["adjective"], u)
                        continue
            if set(senses) == {"adjective", "adverb", "verb"}:
                from .patterns import is_bare_verb_form

                fold = u.features.get("fold", "")
                lemma = reg.verb_lemmas.get(fold, fold)
                if _auxiliary_licenses_bare_verb(reading, u, reg) or (
                    prev_u is not None
                    and reg.word_in_category(prev_u.features.get("lemma", ""), "infinitival_marker")
                    and is_bare_verb_form(fold, lemma)
                ):
                    _emit(["verb"], u)
                    continue
                if (
                    next_u is not None
                    and (
                        "noun" in next_u.senses()
                        or (
                            next_u.sense() == "value"
                            and index + 2 < len(reading.units)
                            and "noun" in reading.units[index + 2].senses()
                            and reg.word_in_category(fold, "relative_period_attribute")
                        )
                    )
                    and not (
                        prev_u is not None
                        and prev_u.sense() == "pronoun"
                        and not reg.word_in_category(prev_u.features.get("fold", ""), "possessive_determiner")
                        and not reg.word_in_category(prev_u.features.get("fold", ""), "animate_object_pronoun")
                    )
                    and not (
                        prev_u is not None
                        and prev_u.sense() == "noun"
                        and prev_u.features.get("number") == "plural"
                        and reg.word_in_category(fold, "event_duration_verb")
                        and next_u.sense() == "value"
                    )
                ):
                    _emit(["adjective"], u)
                    continue
                if next_u is not None and (
                    next_u.sense() == "article"
                    or reg.word_in_category(next_u.features.get("fold", ""), "possessive_determiner")
                    or reg.word_in_category(next_u.features.get("fold", ""), "animate_object_pronoun")
                ):
                    _emit(["verb"], u)
                    continue
                if (
                    prev_u is not None
                    and prev_u.sense() == "pronoun"
                    and not reg.word_in_category(prev_u.features.get("fold", ""), "possessive_determiner")
                    and not reg.word_in_category(prev_u.features.get("fold", ""), "animate_object_pronoun")
                ):
                    _emit(["verb"], u)
                    continue
                if (
                    prev_u is not None
                    and prev_u.sense() == "noun"
                    and prev_u.features.get("number") == "plural"
                    and reg.word_in_category(fold, "event_duration_verb")
                    and next_u is not None
                    and (next_u.sense() in ("value", "preposition") or "value" in next_u.features)
                ):
                    _emit(["verb"], u)
                    continue
                cursor = index - 1
                while cursor >= 0 and (
                    reading.units[cursor].sense() in ("adverb", "negator")
                    or "adverb" in reading.units[cursor].senses()
                ):
                    cursor -= 1
                if (
                    cursor >= 0
                    and reading.units[cursor].sense() == "verb"
                    and (
                        reg.word_in_category(reading.units[cursor].features.get("fold", ""), "copula")
                        or reg.word_in_category(
                            reading.units[cursor].features.get("lemma", ""),
                            "predicative_linking_verb",
                        )
                    )
                ):
                    _emit(["adjective"], u)
                    continue
                if any(
                    (p.sense() == "verb" or resolved.get(p.uid) == "verb")
                    and not reg.word_in_category(p.features.get("fold", ""), "copula")
                    for p in reading.units[:index]
                ):
                    _emit(["adverb"], u)
                    continue
        if set(u.senses()) == {"adjective", "preposition"}:
            prev_u = reading.units[index - 1] if index > 0 else None
            next_u = reading.units[index + 1] if index + 1 < len(reading.units) else None
            if (
                prev_u is not None
                and (
                    prev_u.sense() in ("article", "value", "quantifier")
                    or reg.word_in_category(prev_u.features.get("fold", ""), "possessive_determiner")
                )
                and next_u is not None
                and "noun" in next_u.senses()
            ):
                _emit(["adjective"], u)
                continue
            cursor = index - 1
            while cursor >= 0 and reading.units[cursor].sense() in ("adverb", "negator"):
                cursor -= 1
            if (
                cursor >= 0
                and reading.units[cursor].sense() == "verb"
                and (
                    reg.word_in_category(reading.units[cursor].features.get("fold", ""), "copula")
                    or reg.word_in_category(
                        reading.units[cursor].features.get("lemma", ""),
                        "predicative_linking_verb",
                    )
                )
                and (next_u is None or next_u.sense() in ("punct", "conjunction"))
            ):
                _emit(["adjective"], u)
                continue
        if set(senses) == {"adjective", "noun", "verb"}:
            from .patterns import is_bare_verb_form, is_past_participle_form

            fold = u.features.get("fold", "")
            lemma = reg.verb_lemmas.get(fold, fold)
            next_u = reading.units[index + 1] if index + 1 < len(reading.units) else None
            if (
                fold in reg.singular_to_plural
                and is_bare_verb_form(fold, lemma)
                and not is_past_participle_form(fold, lemma, reg)
                and (next_u is None or next_u.sense() in ("punct", "conjunction"))
            ):
                cursor = index - 1
                while cursor >= 0 and (
                    reading.units[cursor].sense() in ("adverb", "negator")
                    or reg.word_in_category(reading.units[cursor].features.get("fold", ""), "either_marker")
                ):
                    cursor -= 1
                if (
                    cursor >= 0
                    and reading.units[cursor].sense() == "verb"
                    and reg.word_in_category(reading.units[cursor].features.get("fold", ""), "copula")
                ):
                    options.append(["adjective"])
                    continue
        if set(senses) == {"adjective", "adverb", "noun"}:
            prev_u = reading.units[index - 1] if index > 0 else None
            next_u = reading.units[index + 1] if index + 1 < len(reading.units) else None
            fold = u.features.get("fold", "")
            if reg.word_in_category(fold, "compass_direction_adverb"):
                if (
                    prev_u is not None
                    and (
                        reg.word_in_category(prev_u.features.get("fold", ""), "distance_modifier")
                        or (
                            prev_u.sense() == "noun"
                            and (
                                "value" in prev_u.features
                                or reg.word_in_category(prev_u.features.get("lemma", ""), "length_measure")
                            )
                        )
                    )
                ):
                    _emit(["adverb"], u)
                    continue
                if (
                    prev_u is not None
                    and prev_u.sense() == "article"
                    and next_u is not None
                    and "noun" in next_u.senses()
                ):
                    _emit(["adjective"], u)
                    continue
                if (
                    prev_u is not None
                    and prev_u.sense() in ("article", "preposition")
                    and (next_u is None or "noun" not in next_u.senses())
                ):
                    _emit(["noun"], u)
                    continue
                if (
                    any(
                        (p.sense() == "verb" or resolved.get(p.uid) == "verb")
                        and not reg.word_in_category(p.features.get("fold", ""), "copula")
                        for p in reading.units[:index]
                    )
                    and (next_u is None or next_u.sense() in ("punct", "conjunction", "preposition"))
                ):
                    _emit(["adverb"], u)
                    continue
        if set(senses) == {"adjective", "multiplier"}:
            next_u = reading.units[index + 1] if index + 1 < len(reading.units) else None
            if next_u is not None and next_u.sense() in ("comparative", "particle"):
                _emit(["multiplier"], u)
                continue
        if set(senses) == {"adjective", "comparative", "verb"}:
            from .patterns import is_bare_verb_form

            prev_u = reading.units[index - 1] if index > 0 else None
            next_u = reading.units[index + 1] if index + 1 < len(reading.units) else None
            fold = u.features.get("fold", "")
            lemma = reg.verb_lemmas.get(fold, fold)
            if (
                (
                    next_u is not None
                    and next_u.sense() == "particle"
                    and reg.word_in_category(next_u.features.get("fold", ""), "relational_marker")
                )
                or (
                    prev_u is not None
                    and (
                        "value" in prev_u.features
                        or (
                            prev_u.sense() == "noun"
                            and index >= 2
                            and reading.units[index - 2].sense() == "value"
                        )
                    )
                )
            ):
                _emit(["comparative"], u)
                continue
            if _auxiliary_licenses_bare_verb(reading, u, reg) or (
                prev_u is not None
                and reg.word_in_category(prev_u.features.get("lemma", ""), "infinitival_marker")
                and is_bare_verb_form(fold, lemma)
            ):
                _emit(["verb"], u)
                continue
            if (
                prev_u is not None
                and _eff_sense(prev_u, resolved) in ("name", "pronoun", "noun")
                and not reg.word_in_category(prev_u.features.get("fold", ""), "possessive_determiner")
                and next_u is not None
                and (
                    next_u.sense() in ("article", "quantifier")
                    or reg.word_in_category(next_u.features.get("fold", ""), "possessive_determiner")
                    or reg.word_in_category(next_u.features.get("fold", ""), "animate_object_pronoun")
                )
            ):
                _emit(["verb"], u)
                continue
            if (
                next_u is not None
                and "noun" in next_u.senses()
                and (
                    (prev_u is not None and prev_u.sense() == "article")
                    or not _adposition_licenses_noun(reading, next_u, reg)
                )
            ):
                _emit(["adjective"], u)
                continue
            cursor = index - 1
            while cursor >= 0 and reading.units[cursor].sense() in ("adverb", "negator"):
                cursor -= 1
            if (
                cursor >= 0
                and reading.units[cursor].sense() == "verb"
                and (
                    reg.word_in_category(reading.units[cursor].features.get("fold", ""), "copula")
                    or reg.word_in_category(
                        reading.units[cursor].features.get("lemma", ""),
                        "predicative_linking_verb",
                    )
                )
            ):
                _emit(["comparative"], u)
                continue
        if set(senses) == {"adverb", "noun", "verb"}:
            prev_u = reading.units[index - 1] if index > 0 else None
            next_u = reading.units[index + 1] if index + 1 < len(reading.units) else None
            if _nominal_position_licenses_noun(reading, u, reg, resolved) or (
                prev_u is not None
                and prev_u.sense() in ("article", "preposition", "interrogative", "quantifier", "value", "possessive")
            ):
                _emit(["noun"], u)
                continue
            if (
                next_u is not None
                and next_u.sense() == "preposition"
                and any(
                    (p.sense() == "verb" or resolved.get(p.uid) == "verb")
                    for p in reading.units[:index]
                )
            ):
                _emit(["adverb"], u)
                continue
            if _auxiliary_licenses_bare_verb(reading, u, reg) or (
                prev_u is not None
                and _eff_sense(prev_u, resolved) in ("name", "pronoun", "noun")
                and next_u is not None
                and next_u.sense() in ("article", "noun", "name", "pronoun", "value")
            ):
                _emit(["verb"], u)
                continue
        if set(senses) == {"adjective", "adverb", "comparative"}:
            prev_u = reading.units[index - 1] if index > 0 else None
            next_u = reading.units[index + 1] if index + 1 < len(reading.units) else None
            if (
                (
                    next_u is not None
                    and next_u.sense() == "particle"
                    and reg.word_in_category(next_u.features.get("fold", ""), "relational_marker")
                )
                or (
                    prev_u is not None
                    and (
                        "value" in prev_u.features
                        or (
                            prev_u.sense() == "noun"
                            and index >= 2
                            and reading.units[index - 2].sense() == "value"
                        )
                    )
                )
            ):
                _emit(["comparative"], u)
                continue
            if (
                next_u is not None
                and "noun" in next_u.senses()
                and (
                    (prev_u is not None and prev_u.sense() == "article")
                    or not _adposition_licenses_noun(reading, next_u, reg)
                )
            ):
                _emit(["adjective"], u)
                continue
            if any(
                (p.sense() == "verb" or resolved.get(p.uid) == "verb")
                and not reg.word_in_category(p.features.get("fold", ""), "copula")
                for p in reading.units[:index]
            ):
                _emit(["adverb"], u)
                continue
        if set(senses) == {"adjective", "adverb"}:
            prev_u = reading.units[index - 1] if index > 0 else None
            next_u = reading.units[index + 1] if index + 1 < len(reading.units) else None
            fold = u.features.get("fold", "")
            # 1. Interrogative degree phrase ("How long/high/fast/deep" -> adj;
            #    "How far" with distance_modifier -> adv).
            if prev_u is not None and prev_u.sense() == "interrogative":
                if reg.word_in_category(fold, "distance_modifier"):
                    _emit(["adverb"], u)
                else:
                    _emit(["adjective"], u)
                continue
            # 2. Post-measure dimension or supplemental amount ("10 feet high",
            #    "6 feet long", "12000 meters long", "61 pages long", "$10 extra"),
            #    before or after count condensation.
            if (
                prev_u is not None
                and _eff_sense(prev_u, resolved) == "noun"
                and (
                    "value" in prev_u.features
                    or (index >= 2 and reading.units[index - 2].sense() == "value")
                )
                and (
                    reg.word_in_category(fold, "linear_unit_dimension_adjective")
                    or reg.word_in_category(fold, "vertical_degree")
                    or reg.word_in_category(fold, "duration_extent_descriptor")
                    or reg.word_in_category(fold, "length_dimension_adjective")
                    or reg.word_in_category(fold, "supplemental_amount_attribute")
                )
            ):
                _emit(["adjective"], u)
                continue
            # 2b. Comparative-equative predicate after 'as' ('was twice as long',
            #     'is 2 feet high, 18 inches wide, and 3/2 as long as it is wide').
            if (
                prev_u is not None
                and prev_u.sense() == "particle"
                and reg.word_in_category(prev_u.features.get("fold", ""), "equative_marker")
            ):
                if (
                    next_u is not None
                    and next_u.sense() == "particle"
                    and reg.word_in_category(next_u.features.get("fold", ""), "equative_marker")
                    and (
                        reg.word_in_category(fold, "length_dimension_adjective")
                        or reg.word_in_category(fold, "duration_extent_descriptor")
                        or reg.word_in_category(fold, "vertical_degree")
                    )
                ):
                    _emit(["adjective"], u)
                    continue
                cursor = index - 2
                while cursor >= 0 and reading.units[cursor].sense() in ("multiplier", "adverb", "negator", "fraction"):
                    cursor -= 1
                if (
                    cursor >= 0
                    and reading.units[cursor].sense() == "verb"
                    and (
                        reg.word_in_category(reading.units[cursor].features.get("fold", ""), "copula")
                        or reg.word_in_category(
                            reading.units[cursor].features.get("lemma", ""),
                            "predicative_linking_verb",
                        )
                    )
                ):
                    _emit(["adjective"], u)
                    continue
            # 2b. Predicative adjective after copula + excess-degree adverb before
            #     an infinitive ("is too long to air", "was too heavy to lift"):
            #     `too <adj> to <verb>` is adjectival, never a focus adverb.
            if (
                prev_u is not None
                and prev_u.sense() == "adverb"
                and reg.word_in_category(prev_u.features.get("fold", ""), "excess_degree_adverb")
                and next_u is not None
                and next_u.sense() == "preposition"
                and index >= 2
                and reading.units[index - 2].sense() == "verb"
                and reg.word_in_category(reading.units[index - 2].features.get("fold", ""), "copula")
            ):
                _emit(["adjective"], u)
                continue
            # 3. Focus/restriction/residual adverbs before non-noun phrase starters
            #    ("only 5", "just 3", "still has", "halfway full", "even more",
            #    "pretty tall", "extra large", "straight ahead", "far better").
            is_focus_adv = any(
                reg.word_in_category(fold, c)
                for c in (
                    "restrictive_focus_adverb",
                    "restriction_adverb",
                    "capacity_residual_adverb",
                    "flexible_holding_anchor_adverb",
                    "fractional_fill_adverb",
                    "partial_progress_adverb",
                )
            )
            if (
                next_u is not None
                and (
                    next_u.sense() in ("verb", "auxiliary", "modal", "negator", "comparative", "adverb", "preposition", "fraction")
                    or resolved.get(next_u.uid) == "verb"
                    or (
                        next_u.sense() == "adjective"
                        and not (
                            prev_u is not None
                            and prev_u.sense() == "article"
                            and reg.word_in_category(fold, "supplemental_amount_attribute")
                        )
                    )
                    or (
                        is_focus_adv
                        and (
                            next_u.sense() in ("value", "article", "quantifier", "name", "pronoun")
                            or "value" in next_u.features
                            or (
                                "verb" in next_u.senses()
                                and prev_u is not None
                                and _eff_sense(prev_u, resolved) in ("name", "pronoun", "noun")
                            )
                        )
                    )
                    or (
                        prev_u is None
                        and next_u.sense() in ("value", "article", "quantifier", "name", "pronoun")
                    )
                    or (
                        prev_u is not None
                        and prev_u.sense() in ("verb", "conjunction", "punct", "preposition")
                        and next_u.sense() in ("value", "article", "name", "pronoun")
                        and not (
                            reg.word_in_category(fold, "supplemental_amount_attribute")
                            and "value" in next_u.features
                        )
                    )
                )
            ):
                _emit(["adverb"], u)
                continue
            # 4. Sentence-initial discourse adverb before punctuation ("First, ...",
            #    "Overall, ...", "Sure, ...").
            if (
                next_u is not None
                and next_u.surface == ","
                and all(p.sense() in ("conjunction", "adverb", "punct") for p in reading.units[:index])
            ):
                _emit(["adverb"], u)
                continue
            # 5. Post-indefinite / post-interrogative modifier ("anyone else",
            #    "what else", "nothing else").
            if (
                prev_u is not None
                and (
                    prev_u.sense() == "interrogative"
                    or reg.word_in_category(prev_u.features.get("fold", ""), "indefinite_pronoun")
                )
                and (next_u is None or "noun" not in next_u.senses())
            ):
                _emit(["adverb"], u)
                continue
            # 6. Prenominal adjective before an uncounted head noun or count+noun
            #    ("a fast car", "an extra 7 dollars", "the last two years",
            #    "a week long race", "an only child", "even numbers", "a close friend").
            #    Keep "the only <noun>" adverbial for explicit restriction rules
            #    (and keep "walked straight home" adverbial before noun/adverb words).
            next_is_counted_np = (
                next_u is not None
                and next_u.sense() == "value"
                and index + 2 < len(reading.units)
                and "noun" in reading.units[index + 2].senses()
                and prev_u is not None
                and (
                    prev_u.sense() in ("article", "possessive")
                    or reg.word_in_category(prev_u.features.get("fold", ""), "possessive_determiner")
                )
            )
            if (
                next_u is not None
                and not (
                    reg.word_in_category(fold, "restriction_adverb")
                    and prev_u is not None
                    and reg.word_in_category(prev_u.features.get("fold", ""), "definite_article")
                )
                and (
                    next_is_counted_np
                    or (
                        "noun" in next_u.senses()
                        and not _adposition_licenses_noun(reading, next_u, reg)
                        and (
                            "adverb" not in next_u.senses()
                            or (
                                prev_u is not None
                                and (
                                    prev_u.sense() == "article"
                                    or reg.word_in_category(prev_u.features.get("fold", ""), "possessive_determiner")
                                )
                            )
                        )
                        and (
                            "value" not in next_u.features
                            or reg.word_in_category(fold, "supplemental_amount_attribute")
                        )
                        and (
                            prev_u is None
                            or prev_u.sense() in (
                                "article", "value", "quantifier", "preposition",
                                "adjective", "possessive", "verb", "conjunction", "punct",
                            )
                            or (prev_u.sense() == "noun" and "value" not in prev_u.features and prev_u.features.get("number") != "plural")
                            or resolved.get(prev_u.uid) == "verb"
                            or reg.word_in_category(prev_u.features.get("fold", ""), "possessive_determiner")
                        )
                    )
                )
            ):
                _emit(["adjective"], u)
                continue
            if (
                reg.word_in_category(fold, "restriction_adverb")
                and prev_u is not None
                and reg.word_in_category(prev_u.features.get("fold", ""), "definite_article")
            ):
                _emit(["adverb"], u)
                continue
            # 7. Predicative adjective after copula or linking verb ("The car is fast.",
            #    "The test is hard.", "The number is even.", "Tom is alone.").
            cursor = index - 1
            while cursor >= 0 and reading.units[cursor].sense() in ("adverb", "negator"):
                cursor -= 1
            if (
                cursor >= 0
                and reading.units[cursor].sense() == "verb"
                and (
                    reg.word_in_category(reading.units[cursor].features.get("fold", ""), "copula")
                    or reg.word_in_category(
                        reading.units[cursor].features.get("lemma", ""),
                        "predicative_linking_verb",
                    )
                )
            ):
                _emit(["adjective"], u)
                continue
            # 8. Post-verbal manner / degree / timing adverb ("Tom ran fast.",
            #    "Mary worked hard.", "Ana arrived early.", "Tom lived alone.").
            if any(
                (p.sense() == "verb" or resolved.get(p.uid) == "verb")
                and not reg.word_in_category(p.features.get("fold", ""), "copula")
                for p in reading.units[:index]
            ):
                _emit(["adverb"], u)
                continue
        # Article + aggregate (+ adverb/adjective) + noun ("the average number",
        # "the average daily allowance"): an aggregate after an article before a
        # noun phrase cannot be a finite verb.
        if (
            "aggregate" in senses
            and "verb" in senses
            and index > 0
            and reading.units[index - 1].sense() == "article"
        ):
            agg_k = index + 1
            while agg_k < len(reading.units) and reading.units[agg_k].sense() in ("adverb", "adjective"):
                agg_k += 1
            if agg_k < len(reading.units) and "noun" in reading.units[agg_k].senses():
                _emit(["aggregate"], u)
                continue
        # Article + aggregate + [noun, verb] head ("the average number of days"):
        # a nominal head preceded by `<article> <aggregate>` and followed by a
        # preposition cannot be a finite verb.
        if (
            "noun" in senses
            and "verb" in senses
            and index >= 2
            and reading.units[index - 2].sense() == "article"
            and _eff_sense(reading.units[index - 1], resolved) == "aggregate"
            and (
                index + 1 == len(reading.units)
                or reading.units[index + 1].sense() in ("preposition", "punct", "conjunction")
            )
        ):
            _emit(["noun"], u)
            continue
        # Infinitive complement after `too <adjective> to` ("too long to air and ..."):
        # `to <bare-verb>` immediately following `<excess_degree_adverb> <adjective> to`
        # before a clause boundary or coordinator is verbal.
        if (
            "verb" in senses
            and "noun" in senses
            and index >= 3
            and reg.word_in_category(reading.units[index - 1].features.get("fold", ""), "infinitival_marker")
            and _eff_sense(reading.units[index - 2], resolved) == "adjective"
            and reg.word_in_category(reading.units[index - 3].features.get("fold", ""), "excess_degree_adverb")
            and (
                index + 1 == len(reading.units)
                or reading.units[index + 1].sense() in ("conjunction", "punct", "preposition")
            )
        ):
            _emit(["verb"], u)
            continue
        # Elided existential/possessive nominal after `<conjunction> <adverb> <noun/verb> <preposition> <value>`
        # ("but currently space for 4 more"): bare plural-verb homograph in a
        # contrastive adverbial remnant before `for <value>` is nominal.
        if (
            "noun" in senses
            and "verb" in senses
            and index >= 2
            and reading.units[index - 2].sense() == "conjunction"
            and reading.units[index - 1].sense() == "adverb"
            and index + 2 < len(reading.units)
            and reading.units[index + 1].sense() == "preposition"
            and reading.units[index + 2].sense() == "value"
            and (
                (u_ent := reg.lexicon.get(u.features.get("fold", ""))) is not None
                and u_ent.number_for_sense("verb") == "plural"
            )
        ):
            _emit(["noun"], u)
            continue
        # Subject + [verb, adjective] past-tense verb before an article/object
        # ("A teacher determined the average daily allowance..."): cannot be an
        # adjective between a nominal subject and an article-introduced NP.
        if (
            set(senses) == {"verb", "adjective"}
            and index > 0
            and _eff_sense(reading.units[index - 1], resolved) in ("noun", "name", "pronoun")
            and not reg.word_in_category(reading.units[index - 1].features.get("fold", ""), "possessive_determiner")
            and index + 1 < len(reading.units)
            and reading.units[index + 1].sense() == "article"
        ):
            _emit(["verb"], u)
            continue
        # Numeric index head before a cardinal ("Tom reached level 4",
        # "Fia had 4 students in level 35"): applies even when the head also
        # carries a verb sense (`level` = [adjective, noun, verb]).
        if (
            "noun" in senses
            and reg.word_in_category(u.features.get("fold", ""), "numeric_index_head")
            and index + 1 < len(reading.units)
            and reading.units[index + 1].sense() == "value"
        ):
            _emit(["noun"], u)
            continue
        # Area/volume unit modifier before a noun ("in square feet", "per square
        # meter", "What is square root of 144?"): eliminate the verb sense;
        # preserve `[adjective, noun]` before a length unit for construction
        # matching, and commit `adjective` before non-length nouns ("square root").
        if (
            "verb" in senses
            and "adjective" in senses
            and "noun" in senses
            and reg.word_in_category(u.features.get("fold", ""), "area_unit_modifier")
            and index + 1 < len(reading.units)
            and "noun" in reading.units[index + 1].senses()
        ):
            next_head = reading.units[index + 1]
            next_lemma = reg.plural_to_singular.get(
                next_head.features.get("fold", ""), next_head.features.get("fold", "")
            )
            if not reg.word_in_category(next_lemma, "length_unit"):
                _emit(["adjective"], u)
                continue
            senses = [s for s in senses if s != "verb"]
        # Coordination symmetry with a proper name ("Bridge and Sarah have $3"):
        # a bare word coordinated directly with a proper name before a clause
        # predicate is nominal, never a verb.
        if (
            "noun" in senses
            and "verb" in senses
            and (index == 0 or reading.units[index - 1].sense() in ("punct", "conjunction", "preposition"))
            and index + 2 < len(reading.units)
            and reading.units[index + 1].sense() == "conjunction"
            and reading.units[index + 2].sense() == "name"
            and any("verb" in later.senses() for later in reading.units[index + 3:])
        ):
            _emit(["noun"], u)
            continue
        # Eliminate 'verb' from 3+ sense `[adjective, noun, verb]` words in a
        # nominal position so they receive the exact same adjective-vs-noun
        # treatment as 2-sense `[adjective, noun]` words (preserving guards
        # like `area_unit_modifier` for "15 square meters" / "how many square feet").
        if (
            "verb" in senses
            and len(senses) >= 3
            and "noun" in senses
            and (
                _nominal_position_licenses_noun(reading, u, reg, resolved)
                or (
                    "adjective" in senses
                    and index > 0
                    and reading.units[index - 1].sense() == "interrogative"
                    and index + 1 < len(reading.units)
                    and "noun" in reading.units[index + 1].senses()
                )
            )
        ):
            senses = [s for s in senses if s != "verb"]
        if set(senses) == {"adjective", "noun"}:
            prev_u = reading.units[index - 1] if index > 0 else None
            next_u = reading.units[index + 1] if index + 1 < len(reading.units) else None
            fold = u.features.get("fold", "")
            if (
                reg.word_in_category(fold, "numeric_index_head")
                and next_u is not None
                and next_u.sense() == "value"
            ):
                _emit(["noun"], u)
                continue
            if (
                prev_u is not None
                and prev_u.sense() == "value"
                and prev_u.features.get("value_kind") == "count"
                and reg.word_in_category(fold, "duration_measure")
                and next_u is not None
                and reg.word_in_category(
                    next_u.features.get("fold", ""), "duration_extent_descriptor"
                )
            ):
                _emit(["noun"], u)
                continue
            if (
                prev_u is not None
                and reg.word_in_category(
                    prev_u.features.get("fold", ""), "duration_extent_descriptor"
                )
                and reg.word_in_category(fold, "creative_work_noun")
                and (
                    next_u is None
                    or next_u.sense() in ("punct", "preposition", "verb", "conjunction")
                )
            ):
                _emit(["noun"], u)
                continue
            if (
                not reg.word_in_category(fold, "area_unit_modifier")
                and reg.attrs.get(fold, {}).get("ordinal_index") is None
            ):
                if (
                    next_u is not None
                    and "noun" in next_u.senses()
                    and not _adposition_licenses_noun(reading, next_u, reg)
                    and (
                        prev_u is None
                        or prev_u.sense() in (
                            "article", "value", "quantifier", "preposition",
                            "adjective", "punct", "conjunction", "verb", "possessive",
                        )
                        or (
                            prev_u.sense() == "interrogative"
                            and not reg.word_in_category(
                                fold, "good_item_quality_adjective"
                            )
                        )
                        or resolved.get(prev_u.uid) == "verb"
                        or reg.word_in_category(prev_u.features.get("fold", ""), "possessive_determiner")
                    )
                ):
                    _emit(["adjective"], u)
                    continue
                if (
                    not (next_u is not None and "noun" in next_u.senses())
                    and (
                        _nominal_position_licenses_noun(reading, u, reg, resolved)
                        or (prev_u is not None and prev_u.sense() == "rate")
                        or (
                            prev_u is not None
                            and _eff_sense(prev_u, resolved) == "noun"
                            and (next_u is None or next_u.sense() in ("punct", "preposition", "verb", "conjunction"))
                        )
                    )
                ):
                    _emit(["noun"], u)
                    continue
            # Bare predicative `[adjective, noun]` after a copula or linking
            # verb ("The box is light", "The room is dark", "The floor is
            # concrete", "The teacher is patient") resolves to adjective.
            if next_u is None or next_u.sense() in ("punct", "conjunction", "preposition", "adverb"):
                cursor = index - 1
                while cursor >= 0 and (
                    reading.units[cursor].sense() in ("adverb", "negator")
                    or "adverb" in reading.units[cursor].senses()
                ):
                    cursor -= 1
                if (
                    cursor >= 0
                    and reading.units[cursor].sense() == "verb"
                    and (
                        reg.word_in_category(reading.units[cursor].features.get("fold", ""), "copula")
                        or reg.word_in_category(
                            reading.units[cursor].features.get("lemma", ""),
                            "predicative_linking_verb",
                        )
                    )
                ):
                    _emit(["adjective"], u)
                    continue
        # Bare singular noun modifier + noun/plural-verb head with no preceding
        # clause governor ("modelling contest", "beauty contest", "water bottle
        # costs $2"): a singular noun cannot take a bare plural verb without an
        # auxiliary, modal, bare-infinitive governor, or coordinated subject.
        if (
            "noun" in senses
            and "verb" in senses
            and index == 1
            and _eff_sense(reading.units[0], resolved) == "noun"
            and reading.units[0].features.get("number") == "singular"
            and reading.units[0].features.get("fold", "") not in reg.plural_to_singular
            and (
                (u_entry := reg.lexicon.get(u.features.get("fold", ""))) is not None
                and u_entry.number_for_sense("verb") == "plural"
            )
            and (
                index + 1 == len(reading.units)
                or reading.units[index + 1].sense() in ("verb", "auxiliary", "modal")
            )
        ):
            _emit(["noun"], u)
            continue
        # Compound-noun modifier or head where one or both components are
        # `[noun, verb]` homographs ("selling candy bars than Mary", "spent $5
        # on candy bars", "spent $20 on work pants", "wash all the bath towels",
        # "The bath towels are wet").
        if "noun" in senses and "verb" in senses and index > 0:
            from .patterns import is_bare_verb_form, is_past_participle_form

            def _is_plural_noun_form(unit_u: Unit) -> bool:
                f = unit_u.features.get("fold", "")
                if f in reg.plural_to_singular:
                    return True
                ent = reg.lexicon.get(f)
                return (
                    ent is not None
                    and ent.number == "plural"
                    and ent.number_for_sense("verb") == "singular"
                )

            u_fold = u.features.get("fold", "")
            u_lemma = reg.verb_lemmas.get(u_fold, u_fold)
            prev_u = reading.units[index - 1]
            next_u = reading.units[index + 1] if index + 1 < len(reading.units) else None
            # Sentence-initial conditional adjective + [noun, verb] + comma
            # ('Absent rain, Tom buys 5 apples.'): the bare noun is the object
            # of the conditional adjective, never an imperative verb.
            if (
                index == 1
                and reg.word_in_category(prev_u.features.get("fold", ""), "conditional_adjective")
                and next_u is not None
                and next_u.sense() == "punct"
            ):
                _emit(["noun"], u)
                continue
            # Multiplicative operator [noun, verb] ('times') immediately after
            # a fraction or value and before comparative 'as' ('seven eighths
            # times as many grams of flour'): nominal multiplier, never 3sg verb.
            if (
                reg.operators.get(u_fold) == "*"
                and prev_u.sense() in ("fraction", "value")
                and next_u is not None
                and next_u.sense() == "particle"
            ):
                _emit(["noun"], u)
                continue
            # Prepositional 'to' + substance/mixture [noun, verb] at clause end
            # ('added 0 gallons of pure ethanol to brine.'): prepositional
            # destination noun, never an objectless infinitive verb.
            if (
                reg.word_in_category(prev_u.features.get("lemma", prev_u.features.get("fold", "")), "infinitival_marker")
                and (next_u is None or next_u.sense() in ("punct", "conjunction"))
                and (
                    reg.word_in_category(u_fold, "mixture_substance")
                    or reg.word_in_category(u_fold, "substance")
                    or reg.word_in_category(u_fold, "liquid")
                )
            ):
                _emit(["noun"], u)
                continue
            # Wage predicate + '-ing' service_activity_verb + plural object
            # ('earn painting gates last week'): the '-ing' complement is the
            # service verb, allowing the following plural/3sg homograph to read
            # as its nominal direct object.
            if (
                u_fold.endswith("ing")
                and u_lemma != u_fold
                and reg.word_in_category(u_lemma, "service_activity_verb")
                and (prev_u.sense() == "verb" or resolved.get(prev_u.uid) == "verb")
                and reg.word_in_category(
                    prev_u.features.get("lemma", prev_u.features.get("fold", "")),
                    "wage_verb",
                )
                and next_u is not None
                and "noun" in next_u.senses()
                and _is_plural_noun_form(next_u)
            ):
                _emit(["verb"], u)
                continue
            # Copula + bare [noun, verb] modifier + past-participle
            # [adjective, verb] at clause end ('24 cookies are mint flavored.').
            if (
                is_bare_verb_form(u_fold, u_lemma)
                and not is_past_participle_form(u_fold, u_lemma, reg)
                and not u_fold.endswith("ing")
                and next_u is not None
                and "adjective" in next_u.senses()
                and is_past_participle_form(
                    next_u.features.get("fold", ""),
                    reg.verb_lemmas.get(
                        next_u.features.get("fold", ""), next_u.features.get("fold", "")
                    ),
                    reg,
                )
                and (
                    index + 2 >= len(reading.units)
                    or reading.units[index + 2].sense() in ("punct", "conjunction")
                )
            ):
                cursor_c = index - 1
                while cursor_c >= 0 and (
                    reading.units[cursor_c].sense() in ("adverb", "negator")
                    or "adverb" in reading.units[cursor_c].senses()
                ):
                    cursor_c -= 1
                if cursor_c >= 0 and reading.units[cursor_c].sense() == "verb" and (
                    reg.word_in_category(reading.units[cursor_c].features.get("fold", ""), "copula")
                    or reg.word_in_category(
                        reading.units[cursor_c].features.get("lemma", ""),
                        "predicative_linking_verb",
                    )
                ):
                    _emit(["noun"], u)
                    continue
            # Coordinated 3sg predicate + plural object after a conjunction in
            # a singular-verb clause ('She also washes windows and paints
            # gates.'): two consecutive plural-noun / 3sg-verb homographs after
            # `and` cannot form a plural+plural compound noun.
            if (
                _is_plural_noun_form(u)
                and prev_u.sense() == "conjunction"
                and next_u is not None
                and "noun" in next_u.senses()
                and _is_plural_noun_form(next_u)
                and (
                    index + 2 >= len(reading.units)
                    or reading.units[index + 2].sense() in ("punct", "conjunction", "preposition")
                )
                and any(
                    (
                        p.sense() == "verb"
                        and p.features.get("number") == "singular"
                    )
                    or (
                        resolved.get(p.uid) == "verb"
                        and (pe := reg.lexicon.get(p.features.get("fold", ""))) is not None
                        and pe.number_for_sense("verb") == "singular"
                    )
                    for p in reading.units[:index - 1]
                )
            ):
                _emit(["verb"], u)
                continue
            # Case 1: Singular modifier N1 before a plural-noun head N2 (or a
            # singular geometry_dimension head followed by a count, e.g. 'has
            # side length 5 meters') after a non-subject introducer (never
            # after infinitival 'to', e.g. 'wants to use workweeks'). After
            # comparative 'as'/'than' ('as rose cards'), singular nouns whose
            # verb sense is an irregular past tense ('rose') also qualify.
            if (
                not u_fold.endswith("ing")
                and not _is_plural_noun_form(u)
                and (
                    (
                        is_bare_verb_form(u_fold, u_lemma)
                        and not is_past_participle_form(u_fold, u_lemma, reg)
                    )
                    or prev_u.sense() == "particle"
                )
                and next_u is not None
                and "noun" in next_u.senses()
                and (
                    _is_plural_noun_form(next_u)
                    or (
                        is_bare_verb_form(u_fold, u_lemma)
                        and not is_past_participle_form(u_fold, u_lemma, reg)
                        and reg.word_in_category(
                            next_u.features.get("lemma", next_u.features.get("fold", "")),
                            "geometry_dimension",
                        )
                        and index + 2 < len(reading.units)
                        and "value" in reading.units[index + 2].features
                    )
                )
                and (
                    prev_u.sense() in ("article", "quantifier", "interrogative", "possessive", "particle")
                    or (
                        prev_u.sense() == "preposition"
                        and not reg.word_in_category(
                            prev_u.features.get("lemma", prev_u.features.get("fold", "")),
                            "infinitival_marker",
                        )
                    )
                    or reg.word_in_category(prev_u.features.get("fold", ""), "possessive_determiner")
                    or (
                        (prev_u.sense() == "verb" or resolved.get(prev_u.uid) == "verb")
                        and not reg.word_in_category(prev_u.features.get("fold", ""), "copula")
                        and not reg.word_in_category(prev_u.features.get("lemma", prev_u.features.get("fold", "")), "bare_infinitive_governor")
                        and not reg.word_in_category(prev_u.features.get("lemma", prev_u.features.get("fold", "")), "perception_causative_verb")
                    )
                )
            ):
                _emit(["noun"], u)
                continue
            # Coordinated bare plural priced item in a purchase list (", boots
            # for $40", ", pants for $40", "and cards for $10"): a plural-noun /
            # 3sg-verb homograph immediately after ',' or a conjunction and
            # before 'for <currency>' in a clause with an earlier purchase verb.
            if (
                _is_plural_noun_form(u)
                and (prev_u.surface == "," or prev_u.surface.endswith(",") or prev_u.sense() == "conjunction")
                and next_u is not None
                and next_u.sense() == "preposition"
                and reg.word_in_category(next_u.features.get("fold", ""), "purpose_preposition")
                and index + 2 < len(reading.units)
                and (
                    reading.units[index + 2].sense() in ("value", "currency")
                    or (
                        reading.units[index + 2].features.get("value_kind") == "count"
                        and reg.word_in_category(
                            reading.units[index + 2].features.get("lemma", ""), "currency_unit"
                        )
                    )
                )
                and any(
                    (p.sense() == "verb" or resolved.get(p.uid) == "verb")
                    and (
                        reg.word_in_category(p.features.get("lemma", p.features.get("fold", "")), "purchase")
                        or reg.word_in_category(p.features.get("lemma", p.features.get("fold", "")), "acquire")
                    )
                    for p in reading.units[:index]
                )
            ):
                _emit(["noun"], u)
                continue
            # Case 2b: Bare base-form (plural-verb) singular/mass compound head
            # N2 immediately after `preposition + [article/adj] + singular N1`
            # when the current clause already has a finite verb ("spent $10 on
            # lip gloss, $20 on hand cream, and $30 on bubble gum"): cannot be a
            # finite plural verb after a prepositional singular noun, while
            # keeping "The boys in the store run." (no earlier finite verb) verbal.
            if (
                is_bare_verb_form(u_fold, u_lemma)
                and not is_past_participle_form(u_fold, u_lemma, reg)
                and not u_fold.endswith("ing")
                and (
                    (u_entry := reg.lexicon.get(u_fold)) is not None
                    and u_entry.number_for_sense("verb") == "plural"
                )
                and _eff_sense(prev_u, resolved) == "noun"
                and prev_u.features.get("number") != "plural"
                and prev_u.features.get("fold", "") not in reg.plural_to_singular
                and (
                    next_u is None
                    or next_u.sense() in ("punct", "conjunction", "preposition", "particle")
                )
            ):
                k_gov = index - 2
                while k_gov >= 0 and (
                    reading.units[k_gov].sense() in ("article", "quantifier", "adjective", "possessive")
                    or resolved.get(reading.units[k_gov].uid) == "adjective"
                    or reg.word_in_category(reading.units[k_gov].features.get("fold", ""), "possessive_determiner")
                ):
                    k_gov -= 1
                if (
                    k_gov >= 0
                    and reading.units[k_gov].sense() == "preposition"
                    and any(
                        (p.sense() == "verb" or resolved.get(p.uid) == "verb")
                        for p in reading.units[:k_gov]
                    )
                ):
                    _emit(["noun"], u)
                    continue
            # Case 2: Plural-noun / 3sg-verb head N2 (including plurale tantum
            # nouns such as 'pants') immediately after a singular nominal
            # modifier N1 inside a governed NP (preposition, transitive verb,
            # How many, earlier finite verb in the SAME clause, or followed by
            # a clause predicate) — never matching "The dog barks." or ", but
            # this work results in ...".
            if (
                _is_plural_noun_form(u)
                and _eff_sense(prev_u, resolved) == "noun"
                and prev_u.features.get("number") != "plural"
                and prev_u.features.get("fold", "") not in reg.plural_to_singular
                and (
                    next_u is None
                    or next_u.sense() in ("punct", "conjunction", "preposition", "particle", "auxiliary", "modal", "verb")
                    or resolved.get(next_u.uid) == "verb"
                )
            ):
                # Walk back past contiguous modifiers/articles/quantifiers of N1
                k_gov = index - 2
                while k_gov >= 0 and (
                    reading.units[k_gov].sense() in ("article", "quantifier", "adjective", "possessive")
                    or resolved.get(reading.units[k_gov].uid) == "adjective"
                    or reg.word_in_category(reading.units[k_gov].features.get("fold", ""), "possessive_determiner")
                ):
                    k_gov -= 1
                # Find current clause start so verbs from an earlier conjoined
                # clause (", but this work results in ...") never bleed across.
                clause_start = 0
                for k_cb in range(index - 2, -1, -1):
                    if reading.units[k_cb].sense() in ("punct", "conjunction"):
                        clause_start = k_cb + 1
                        break
                governed_np = (
                    (
                        k_gov >= clause_start
                        and (
                            reading.units[k_gov].sense() in ("preposition", "interrogative", "particle", "verb")
                            or resolved.get(reading.units[k_gov].uid) == "verb"
                        )
                    )
                    or (
                        next_u is not None
                        and (
                            next_u.sense() in ("verb", "auxiliary", "modal")
                            or resolved.get(next_u.uid) == "verb"
                        )
                    )
                    or (
                        not (
                            k_gov >= clause_start
                            and _eff_sense(reading.units[k_gov], resolved) == "noun"
                        )
                        and any(
                            (p.sense() == "verb" or resolved.get(p.uid) == "verb")
                            for p in reading.units[clause_start:index - 1]
                        )
                    )
                )
                if governed_np:
                    _emit(["noun"], u)
                    continue
        # Bare base-form or plural-noun / 3sg-verb [noun, verb] immediately
        # after a finite/progressive non-copula transitive verb ("played tag
        # with 12 kids", "making rolls of tape", "earn painting gates last
        # week"): an ordinary transitive verb cannot take a finite 3sg verb or
        # bare base-form verb complement without 'to'.
        if (
            "noun" in senses
            and "verb" in senses
            and index > 0
            and (
                reading.units[index - 1].sense() == "verb"
                or resolved.get(reading.units[index - 1].uid) == "verb"
            )
        ):
            from .patterns import is_bare_verb_form, is_past_participle_form

            prev_v = reading.units[index - 1]
            prev_v_fold = prev_v.features.get("fold", "")
            prev_v_lemma = prev_v.features.get("lemma", prev_v_fold)
            u_fold = u.features.get("fold", "")
            u_lemma = reg.verb_lemmas.get(u_fold, u_fold)
            u_is_plural_noun = (
                u_fold in reg.plural_to_singular
                or (
                    (u_ent := reg.lexicon.get(u_fold)) is not None
                    and u_ent.number == "plural"
                    and u_ent.number_for_sense("verb") == "singular"
                )
            )
            at_dobj_boundary = (
                index + 1 == len(reading.units)
                or reading.units[index + 1].sense() in ("preposition", "punct", "conjunction")
            )
            if (
                not reg.word_in_category(prev_v_fold, "copula")
                and (
                    (
                        at_dobj_boundary
                        and is_bare_verb_form(u_fold, u_lemma)
                        and not is_past_participle_form(u_fold, u_lemma, reg)
                        and not u_fold.endswith("ing")
                        and not reg.word_in_category(prev_v_lemma, "possession_state")
                        and not reg.word_in_category(prev_v_lemma, "bare_infinitive_governor")
                        and not reg.word_in_category(prev_v_lemma, "perception_causative_verb")
                    )
                    or u_is_plural_noun
                )
            ):
                _emit(["noun"], u)
                continue
        if (
            "noun" in senses
            and "verb" in senses
            and _nominal_position_licenses_noun(reading, u, reg, resolved)
        ):
            if (
                "adjective" in senses
                and index + 1 < len(reading.units)
                and "noun" in reading.units[index + 1].senses()
                and not _adposition_licenses_noun(reading, reading.units[index + 1], reg)
            ):
                _emit(["adjective"], u)
            else:
                _emit(["noun"], u)
            continue
        # Coordinated bare nominal head under a shared article
        # ("an expert or master in your field", "a mentor or guide at school"):
        # a disjunctive conjunction after `<article> <uncounted noun>` followed
        # by a preposition or clause boundary licenses the nominal reading of a
        # bare noun/verb/adjective homograph rather than a verb or prenominal
        # modifier.
        if (
            "noun" in senses
            and index >= 3
            and reading.units[index - 3].sense() == "article"
            and _eff_sense(reading.units[index - 2], resolved) == "noun"
            and reading.units[index - 2].features.get("value_kind") != "count"
            and reading.units[index - 1].sense() == "conjunction"
            and reg.word_in_category(
                reading.units[index - 1].features.get("fold", ""),
                "disjunctive_conjunction",
            )
            and (
                index + 1 == len(reading.units)
                or reading.units[index + 1].sense() in ("preposition", "punct")
            )
        ):
            _emit(["noun"], u)
            continue
        if ("modal" in senses and "noun" in senses and index >= 2
                and reading.units[index - 1].words[0].before == "-"
                and _measured_modifier_licenses_noun(reading, u, reg)):
            # A licensed hyphenated measure modifies the holder. An ordinary
            # counted subject followed by a modal has no such modifier.
            options.append(["noun"])
            continue
        if "modal" in senses and _nominal_subject_licenses_modal(reading, u, resolved):
            _emit(["modal"], u)
            continue
        if "adjective" in senses and _compatible_head_licenses_adjective(
            reading, u, reg
        ):
            options.append(["adjective"])
            continue
        # An exclusively attributive sense cannot compete for a terminal
        # or verbal position. Keep every other candidate for arbitration.
        if ("adjective" in senses and len(senses) > 1
                and reg.unit_in_category(u, "attributive_only_adjective")):
            senses = [sense for sense in senses if sense != "adjective"]
        if "adverb" in senses and _compatible_predicate_licenses_adverb(reading, u, reg):
            options.append(["adverb"])
            continue
        if "adjective" in senses and _state_licenses_terminal_remnant_adjective(
            reading, u, reg, resolved
        ):
            options.append(["adjective"])
            continue
        if "noun" in senses and (_adposition_licenses_noun(reading, u, reg, resolved)
                                 or _nominal_role_licenses_noun(reading, u, reg)):
            # A partitive complement is a nominal position. Restrict an
            # EXISTING noun candidate; never invent one for a verb-only word.
            _emit(["noun"], u)
            continue
        if (
            "noun" in senses
            and "verb" in senses
            and index > 0
            and "adjective" in reading.units[index - 1].senses()
        ):
            prev_adj = reading.units[index - 1]
            adj_key = (
                prev_adj.features.get("fold", "")
                if "verb" in prev_adj.senses()
                else prev_adj.features.get("lemma", prev_adj.features.get("fold", ""))
            )
            u_fold = u.features.get("fold", "")
            u_noun = reg.plural_to_singular.get(u_fold, u_fold)
            if reg.attribute_applies_to(adj_key, u_noun):
                options.append(["noun"])
                continue
            if (
                prev_adj.senses() == ["adjective"]
                and index >= 2
                and (
                    reading.units[index - 2].sense() in ("preposition", "value", "quantifier", "conjunction")
                    or (
                        reading.units[index - 2].sense() == "verb"
                        and not reg.word_in_category(
                            reading.units[index - 2].features.get("lemma", ""), "copula"
                        )
                        and not reg.word_in_category(
                            reading.units[index - 2].features.get("lemma", ""),
                            "predicative_linking_verb",
                        )
                    )
                )
            ):
                options.append(["noun"])
                continue
        options.append(
            [
                s
                for s in senses
                if not (
                    s in ("auxiliary", "modal")
                    and _article_licenses_noun(reading, u)
                )
            ]
            or senses
        )
    scored: list[tuple[tuple[int, int], tuple[str, ...]]] = []

    unresolved = sum(len(choices) > 1 for choices in options)
    def record_unresolved(stage, reason):
        # A tie in an attached clause cannot erase an independently licensed
        # nominal or predicate in the governing clause.
        boundary = next((u.span[1] for i, u in enumerate(reading.units)
                         if _temporal_participle_with_object(reading, i, reg)), -1)
        for unit, choices in zip(ambiguous, options):
            # An unrelated tie cannot erase a noun selected by its own
            # cardinal, governing adposition, or article. Never decide an open tie.
            index = reading.units.index(unit)
            nominal_head = choices == ["noun"] and (
                (index > 0 and reading.units[index - 1].sense() == "value"
                 and reading.units[index - 1].features.get("value_kind") == "count")
                or _nominal_position_licenses_noun(reading, unit, reg, resolved)
            )
            prenominal_modifier = (
                choices == ["adjective"]
                and reg.attrs.get(unit.features.get("fold", ""), {}).get("ordinal_index") is None
                and index > 0
                and (
                    reading.units[index - 1].sense() in ("article", "quantifier", "interrogative")
                    or bool({"quantifier", "interrogative"} & set(reading.units[index - 1].senses()))
                )
                and index + 1 < len(reading.units)
                and "noun" in reading.units[index + 1].senses()
            )
            if len(choices) == 1 and (unit.span[1] <= boundary or nominal_head or prenominal_modifier):
                reading.record("assign-sense", unit, selected_features(unit, choices[0]),
                               "local grammar uniquely licenses this sense")
            else:
                reading.record(stage, unit, {"ambiguous": True}, reason)

    if unresolved > MAX_AMBIGUOUS_UNITS:
        record_unresolved("ambiguity-overflow", f"{unresolved} unresolved ambiguous units exceeds trial cap")
        return reading
    for assignment in itertools.product(*options):
        trial = copy.deepcopy(reading)
        for u, sense in zip(ambiguous, assignment):
            trial.unit(u.uid).features.update(selected_features(u, sense))
        scored.append((_coverage_score(trial, reg), assignment))
    scored.sort(key=lambda pair: (pair[0], pair[1]))

    best_score, best_assignment = scored[0]
    unique = len(scored) == 1 or scored[1][0] > best_score
    if unique:
        for u, sense in zip(ambiguous, best_assignment):
            reading.record(
                "assign-sense", u,
                selected_features(u, sense),
                f"coverage arbitration: {sense!r} leaves {best_score[0]} unmet",
            )
    else:
        record_unresolved("ambiguous", "no sense assignment covers strictly best — genuinely ambiguous")
    return reading
