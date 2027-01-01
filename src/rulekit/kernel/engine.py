"""The engine: analyze one sentence; solve a whole text.

solve() = premises + trailing question → parse each premise, run pattern
rules, learn facts, saturate, answer, guard. Every step auditable via the
decision trace; the result carries the full epistemic surface (answer OR
why-not + what IS known).
"""

from __future__ import annotations

from datetime import date

import re
from dataclasses import dataclass, field

from ..data.registry import Registry
from . import deixis
from .answer import Answer, answer as run_answer, assumption_records
from .condense import condense, condense_lexical_phrases
from .document import (
    Document,
    _bind_discourse,
    _satisfy_pattern_obligations,
    origo_roles_in_text,
    run_document,
)
from .evaluate import ArithmeticLog
from .facts import FactStore
from .guards import GuardVeto, check as run_guards
from .learn import _has_event_polarity
from .mathtext import normalize_math
from .model import Fact, Obligation, Reading, Relation, Unit
from .patterns import BoundAsk, RuleMatchResult, bound_selection
from .numbers import annotate_numbers
from .obligations import attach_obligations, bind, disambiguate
from .nominal_number import mark_event_quantities, resolve_nominal_numbers
from .senses import annotate_senses, disambiguate_sub_senses
from .tokenize import split_sentences, tokenize

# senses that mark a sentence as a question/task when they LEAD it, and that
# mark the wh-part inside an "If <clause>, <wh…>" sentence. Sense names are
# structure; the WORDS carrying them live in the packs (the constitution).
ASK_CUE_SENSES = frozenset(
    {"interrogative", "auxiliary", "modal", "imperative", "wh_which"}
)


def _has_ask_cue_sense(word: str, reg: Registry) -> bool:
    folded = word.lower().rstrip(",?").replace("\u2019", "'")
    entry = reg.lexicon.get(folded)
    if entry is not None and bool(set(entry.senses) & ASK_CUE_SENSES):
        return True
    for suffix, _expansion in reg.contractions:
        if folded.endswith(suffix) and len(folded) > len(suffix):
            stem_entry = reg.lexicon.get(folded[: -len(suffix)])
            if stem_entry is not None and bool(set(stem_entry.senses) & ASK_CUE_SENSES):
                return True
    return False


# Shared categories (packs/core-english/categories/clauses.yaml) naming
# participial introducers of a leading question-local assumed clause.
ASSUMPTION_MARKER_CATEGORIES = (
    "question_assumption_introducer",
    "clause_assumption_introducer",
)


# Shared categories (packs/core-english/categories/clauses.yaml) naming
# subordinators that can
# open a leading temporal dependent clause ("When X, ..." / "After X, ...").
# Category NAMES are structure, never the words themselves — 'if' stays a
# literal per its own pre-existing skeleton precedent (the check right
# below), but new markers are admitted purely by adding a pack member.
CLAUSE_MARKER_CATEGORIES = ("clause_marker", "clause_marker_prep")


def _leading_temporal_marker(question: str, reg: Registry) -> str | None:
    """The sentence's first word, if it is a registered leading temporal
    clause-marker (category membership only — never a Python word list);
    else None."""
    words = question.split()
    if not words:
        return None
    first = words[0].lower().rstrip(",")
    if any(reg.word_in_category(first, cat) for cat in CLAUSE_MARKER_CATEGORIES):
        return first
    return None


def analyze(
    sentence: str,
    reg: Registry,
    sentence_index: int = 0,
    tracing: bool = True,
    assumption: bool = False,
    *,
    operand=None,
    source=None,
    as_question=False,
) -> Reading:
    if reg.notation:
        from .operands import operand_reading, statement

        if source is None and not as_question:
            operand = statement(sentence, reg)
        if operand and "native" not in dict(operand.fields) and (
            as_question or operand.kind not in reg.notation.shared
        ):
            return operand_reading(source or sentence, operand, sentence_index, tracing, reg,
                                   question=as_question, assumption=assumption)
    reading = tokenize(
        sentence,
        sentence_index,
        tracing=tracing,
        assumption=assumption,
        contractions=reg.contractions,
        currency_symbols=tuple(reg.currencies),
        initialisms=reg.category_members.get("dotted_initialism", ()),
    )
    if operand and "native" not in dict(operand.fields):
        # A lexical measurement is one observation with two descriptions.
        # Keep the normal annotation, obligations and unit identities.
        reading.operand_span = operand
    if operand and "native" in dict(operand.fields):
        reading.native_operand = operand
    annotate_numbers(reading, reg)
    annotate_senses(reading, reg)
    condense_lexical_phrases(reading, reg)
    disambiguate(reading, reg)
    attach_obligations(reading, reg)
    condense(reading, reg)
    bind(reading, reg)
    resolve_nominal_numbers(reading, reg)
    disambiguate_sub_senses(reading, reg)
    mark_event_quantities(reading, reg)
    return reading


@dataclass
class Result:
    answer: Answer
    premises: list[Reading] = field(default_factory=list)
    question: Reading | None = None
    store: FactStore = field(default_factory=FactStore)
    log: ArithmeticLog = field(default_factory=ArithmeticLog)
    veto: GuardVeto | None = None
    document: Document | None = None
    _bound_ask: BoundAsk | None = field(default=None, repr=False, compare=False)
    _reader: str | None = field(default=None, repr=False, compare=False)

    def matched_ask(self, registry: Registry):
        """Authoring can inspect the exact selection for this document."""
        if self.question is None:
            return None
        return bound_selection(self.question, registry, self.store, self._bound_ask)

    @property
    def question_frame(self):
        return self.question.question_frame if self.question else None

    def question_status(self):
        """Separate the selected reader, required references and actual commitment."""
        if self.question is None:
            return None
        gaps = [u.written for u in self.question.units
                if any(o.need == "refers" for o in u.unmet())]
        return dict(reader=self._reader, unresolved_references=gaps,
                    answered=self.answer.committed)

    @property
    def value(self) -> float | str | list[dict[str, str | float]] | None:
        return self.answer.value

    def facts(self) -> list[Fact]:
        return list(self.store.facts)

    @property
    def assumptions(self) -> list[Reading]:
        """Question-local premises, in source order."""
        return [reading for reading in self.premises if reading.assumption]
    def deficiencies(self) -> list[str]:
        out: list[str] = []
        for reading in self.premises + ([self.question] if self.question else []):
            out.extend(reading.deficiencies())
        if self.veto is not None:
            out.append(f"[{self.veto.guard}] {self.veto.reason}")
        return out

    def trace(self) -> list[dict]:
        events: list[dict] = []
        for reading in self.premises + ([self.question] if self.question else []):
            if reading.assumption:
                events.append({
                    "kind": "question-assumption",
                    "sentence": reading.sentence_index,
                    "text": reading.text,
                })
            for d in reading.decisions:
                events.append({"sentence": reading.sentence_index, **d.to_json()})
        if self.question_frame:
            events.append({"kind": "question-evidence", **self.question_frame.record()})
        events.extend(event.to_trace_event() for event in self.store.agreement_ambiguities)
        return events


def _probe_unresolved_references(reading: Reading, *, subject_only: bool = False) -> None:
    """Disposable grammatical targets for routing, never solving evidence."""
    for unit in reading.units:
        if unit.sense() != "pronoun":
            continue
        if subject_only and not any(
            ob.need == "subject" and ob.target is unit
            for head in reading.units for ob in head.obligations()
        ):
            continue
        probe_antecedent = Unit(-1, unit.words, {
            "fold": unit.features.get("fold", unit.surface.casefold()),
            "lemma": unit.features.get("lemma", unit.surface.casefold()),
            "senses": ["name"],
            "number": unit.features.get("number", "singular"),
        })
        updated = list(unit.obligations())
        changed = False
        for index, obligation in enumerate(updated):
            if obligation.need != "refers" or obligation.met:
                continue
            updated[index] = Obligation(obligation.role, obligation.need,
                                        target=probe_antecedent, optional=obligation.optional)
            changed = True
        if changed:
            reading.record("ask-routing-probe", unit, {"obligations": updated},
                           "temporarily admit unresolved pronoun for complete-grammar routing")


def _is_complete_declared_ask(question: str, reg: Registry) -> bool:
    return _structural_ask(question, reg) is not None


def _structural_ask(question, reg, *, reading=None, matched=None):
    """Whether one ask grammar consumes all meaningful question units.

    This is a structural routing proof, not an English phrase heuristic.  It
    lets a pack declare that a leading dependent clause belongs inside an ask
    while preserving the older ``If <premise>, <ask>`` split whenever no
    complete ask owns the whole sentence.
    """
    from .patterns import SKIPPABLE_SENSES, match_ask

    if reading is None:
        reading = analyze(question, reg, tracing=False)
        matched = match_ask(reading, reg)
    if matched is None:
        # Routing happens before the document loop has access to preceding
        # discourse. Give each unresolved pronoun a disposable name-shaped
        # target so the ask matcher can test its *surface grammar* (including
        # repeated slots and selectional roles). This probe never enters solve
        # state; the real question is re-analyzed and must still bind
        # definitively to an actual antecedent before it can answer.
        _probe_unresolved_references(reading)
        matched = match_ask(reading, reg)
    if matched is None:
        return None
    meaningful = {
        unit.uid
        for unit in reading.units
        if unit.sense() not in SKIPPABLE_SENSES
    }
    if meaningful.issubset(matched[2].consumed):
        return matched[0]
    return None


def _leading_assumption_marker(text: str, reg: Registry | None) -> str | None:
    """Literal conditional or a pack-declared question assumption phrase."""
    first = text.split(maxsplit=1)[0].casefold() if text.split() else ""
    if first == "if":
        return first
    if reg is not None:
        markers = set()
        for category in ASSUMPTION_MARKER_CATEGORIES:
            markers.update(reg.cat_members_deep(category))
        for marker in sorted(markers, key=lambda word: (-len(word), word)):
            pattern = r"\s+".join(re.escape(word) for word in marker.split())
            match = re.match(pattern + r"(?=\s|$)", text, re.IGNORECASE)
            if match is not None:
                return match.group()
    return None


def _split_leading_clause(question: str, reg: Registry) -> tuple[str | None, str]:
    """A leading assumption clause becomes a PREMISE, the wh-part the
    question. A cue sense licenses the usual boundary. Other openings need
    a complete declared ask and a complete question-assumption reader.
    'If'/',' are grammatical skeleton; other markers and cues are pack data."""
    marker = _leading_assumption_marker(question, reg)
    if marker is None:
        return None, question
    if _is_complete_declared_ask(question, reg):
        return None, question
    parts = question.split(",")
    for i in range(len(parts) - 1):
        rest = ",".join(parts[i + 1 :]).strip()
        first = rest.split()[0] if rest.split() else ""
        # A declared consequent marker may precede an imperative ask. Keep
        # the marker in the question so its complete grammar must consume it;
        # narrative sequencing alone is not a new question boundary.
        marked_ask = (reg.word_in_category(first.casefold(), "conditional_consequent_marker")
                      and len(rest.split()) > 1
                      and _has_ask_cue_sense(rest.split()[1], reg)
                      and _is_complete_declared_ask(rest, reg))
        clause = ",".join(parts[: i + 1])[len(marker):].strip()
        # Participial introductions require explicit end-to-end licensing;
        # merely preceding a question does not assert the embedded clause.
        if marker != "if" and not _is_declared_question_assumption(
                clause.rstrip(".") + ".", reg, probe_references=True):
            continue
        if (_has_ask_cue_sense(first, reg) or marked_ask
                or _is_complete_declared_ask(rest, reg)
                and _is_declared_question_assumption(
                    clause.rstrip(".") + ".", reg, probe_references=True)):
            return clause.rstrip(".") + ".", rest
    return _split_leading_clause_commaless(question, reg)


def _split_leading_clause_commaless(
    question: str, reg: Registry
) -> tuple[str | None, str]:
    """Comma-less sibling of `_split_leading_clause` — the LEADING mirror of
    increment 53's `_split_trailing_clause_commaless`, reached only when the
    comma path found no split.

    "If he sold 158 cakes and 147 pastries How many more cakes than pastries
    did baker sell?" — SVAMP writes the fused conditional with no comma, so
    the whole clause stays on the QUESTION side and its counts reach no fact.

    THE CAPITAL DOES THE COMMA'S JOB: the cue is a MID-SENTENCE CAPITALIZED
    ask-cue token. `_has_ask_cue_sense` lowercases internally, so the
    capitalization test remains the default boundary. A lowercase cue needs
    two complete declared grammars and explicit question-assumption permission;
    an ordinary embedded question is not enough.

    THE FIRST QUALIFYING BOUNDARY WINS, deliberately NOT the trailing form's
    LAST: the errors are ASYMMETRIC. An early split leaves junk on the
    question side and DECLINES (safe); a late split folds question words
    into a PREMISE and mints facts from unasserted material.

    The promoted clause must carry a digit — which also neutralises a
    capitalised modal-sensed name ('Will', 'May') opening the sentence, since
    the clause before it is empty and hence digit-free."""
    if not question.lower().startswith("if "):
        return None, question
    tokens = question.split()
    for i in range(1, len(tokens)):
        token = tokens[i]
        if not token[:1].isupper():
            # Lowercase fused asks need stronger evidence than the legacy
            # capitalization boundary: both halves must have complete,
            # declared grammars and the premise must opt into assumption
            # scope. The real document still resolves every reference.
            if not _has_ask_cue_sense(token, reg):
                continue
            clause = " ".join(tokens[1:i]).strip().rstrip(",.")
            rest = " ".join(tokens[i:]).strip()
            if (any(ch.isdigit() for ch in clause)
                    and _is_complete_declared_ask(rest, reg)
                    and _is_declared_question_assumption(clause + ".", reg, probe_references=True)):
                return clause + ".", rest
            continue
        if not _has_ask_cue_sense(token, reg):
            continue
        clause = " ".join(tokens[1:i]).strip().rstrip(",").rstrip(".").strip()
        rest = " ".join(tokens[i:]).strip()
        if not clause or not rest or not any(ch.isdigit() for ch in clause):
            return None, question
        return clause + ".", rest
    return None, question


def _split_leading_temporal_clause(question: str, reg: Registry) -> tuple[str | None, str]:
    """'When/After <clause>, <wh…>?' -> the clause is a PREMISE, the wh-part
    stays the question. Sibling of `_split_leading_clause`'s 'if' form: same
    comma / ask-cue-sense split, but the marker is a pack-registered
    clause_marker/clause_marker_prep category member (never a Python word
    list) rather than a literal, and — mirroring `_split_trailing_clause`'s
    (increment 12) safety property — only a clause that carries a digit is
    promoted to a premise; a bare narrative marker with no stated quantity
    ("When she got home, ...") is left alone rather than risk folding a
    non-premise clause into the fold."""
    marker = _leading_temporal_marker(question, reg)
    if marker is None:
        return None, question
    if _is_complete_declared_ask(question, reg):
        return None, question
    parts = question.split(",")
    for i in range(len(parts) - 1):
        rest = ",".join(parts[i + 1 :]).strip()
        first = rest.split()[0] if rest.split() else ""
        if _has_ask_cue_sense(first, reg):
            clause = ",".join(parts[: i + 1])[len(marker) :].strip().lstrip()
            clause = clause.rstrip(".").strip()
            if not clause or not any(ch.isdigit() for ch in clause):
                return None, question
            return clause + ".", rest
    return None, question


def _split_trailing_clause(question: str, reg: Registry) -> tuple[str | None, str]:
    """'<wh…>, if <clause>?' -> the clause is a PREMISE, the wh-part stays
    the question. Mirror of `_split_leading_clause` for the trailing form:
    split at the LAST top-level comma whose following text starts with the
    conditional marker 'if' (already pack lexicon; the literal here is
    grammatical skeleton exactly like the leading form's "if " check), strip
    the trailing '?', and only split when the clause carries a number (a
    bare appositive or 'in total, ...' tail never does) — declining a
    coincidental ", if ..." tail with no number is safer than promoting a
    non-premise to a premise.

    Increment 53: when no top-level comma+'if' split exists at all (a
    comma-less trailing conditional — "How old is Ironman if Thor is 1456
    years old?", no comma anywhere), fall back to `_split_trailing_clause_
    commaless`, which finds the same shape at the LAST ' if ' token
    boundary instead of a comma. The comma path above is untouched byte-
    for-byte; the fallback only runs when it found no split at all."""
    if not question.rstrip().endswith("?"):
        return None, question
    parts = question.split(",")
    split_at = None
    if len(parts) >= 2:
        for i in range(len(parts) - 1):
            rest = ",".join(parts[i + 1 :]).strip()
            first = rest.split()[0].lower() if rest.split() else ""
            if first == "if":
                split_at = i  # keep the LAST such boundary
    if split_at is not None:
        wh_part = ",".join(parts[: split_at + 1]).strip()
        clause_rest = ",".join(parts[split_at + 1 :]).strip()
        clause_body = clause_rest[2:].strip().rstrip("?").rstrip(".").strip()
        if not clause_body or not any(ch.isdigit() for ch in clause_body):
            return None, question
        if not wh_part.endswith("?"):
            wh_part = wh_part.rstrip(".") + "?"
        return clause_body + ".", wh_part
    return _split_trailing_clause_commaless(question)


def _split_trailing_clause_commaless(question: str) -> tuple[str | None, str]:
    """Comma-less sibling of `_split_trailing_clause` (increment 53): only
    reached when the question has no top-level comma+'if' split at all.
    Splits at the LAST ' if ' token boundary of the sentence instead of a
    comma — 'if' stays grammatical skeleton, the identical literal used by
    the comma'd form above and by `_split_leading_clause`. Same safety
    property: the promoted clause must carry a digit, so a bare narrative
    tail ('...to see if that works?', '...wondering if she'll come?') is
    left alone rather than risk folding a non-premise clause into the
    fold. The ' if ' spacing anchors on a whole word, not a substring
    (so 'gift'/'differently' never match), and taking the LAST occurrence
    mirrors the comma'd form's 'keep the LAST such boundary' rule when a
    sentence happens to contain more than one 'if'."""
    stripped = question.rstrip()
    if not stripped.endswith("?"):
        return None, question
    body = stripped[:-1]
    idx = body.lower().rfind(" if ")
    if idx == -1:
        return None, question
    wh_part = body[:idx].rstrip()
    clause_body = body[idx + len(" if ") :].strip().rstrip(".").strip()
    if not wh_part or not clause_body or not any(ch.isdigit() for ch in clause_body):
        return None, question
    return clause_body + ".", wh_part + "?"


_CLAUSE_BOUNDARY = re.compile(r",\s+|(?P<word>[A-Za-z]+)\s+")
# A semicolon also separates list items. Only the complete-clause reader may split it.
_DECLARED_CLAUSE_BOUNDARY = re.compile(r";\s+|" + _CLAUSE_BOUNDARY.pattern)


def _is_conjunction_word(word: str, reg: Registry) -> bool:
    """Same structural sense check `_has_ask_cue_sense` already uses for
    ask-cue words: true when `word` carries the pack-registered
    `conjunction` sense (packs/core-english's 'and' — the ONLY member
    today, but zero words are enumerated here; constitution rule 1).
    `_CLAUSE_BOUNDARY` matches every plain word so this can filter which
    ones are genuine coordinators; `_clause_finite_verb`'s compound-
    subject chain walk uses the same check for the identical reason."""
    entry = reg.lexicon.get(word.lower().rstrip(",.;:"))
    return entry is not None and "conjunction" in entry.senses


def _is_name_token(word: str) -> bool:
    """The SAME structural exception senses.py itself uses: a capitalized,
    not-all-caps word reads as a name — never a Python name list."""
    w = word.rstrip(",.;:")
    return bool(w) and w[:1].isupper() and w[1:].islower()


def _clause_finite_verb(words: list[str], reg: Registry) -> str | None:
    """Walks `words` as SUBJECT (NAME (`and` NAME)*) VERB — a single name,
    or a chain of names joined by 'and' with no other token between them
    ('Ann and Cate'), immediately followed by a registered state/event-
    polarity verb. Returns the verb's lemma, or None if the chain breaks
    on anything else (a pronoun, a comma, a non-name, an unregistered
    word) before a verb is reached — this is what stops a dangling
    compound-OBJECT tail ('..., and she gave more to Idris') from being
    mistaken for a new clause: the tail name passes as a name, but the
    token chain breaks at the pronoun before ever finding a verb reachable
    from that name itself."""
    if not words or not _is_name_token(words[0]):
        return None
    i = 1
    while (
        i + 1 < len(words)
        and _is_conjunction_word(words[i], reg)
        and _is_name_token(words[i + 1])
    ):
        i += 2
    if i >= len(words):
        return None
    fold = words[i].lower().rstrip(",.;:")
    entry = reg.lexicon.get(fold)
    if entry is None or "verb" not in entry.senses:
        return None
    lemma = reg.verb_lemmas.get(fold, fold)
    if reg.word_in_category(lemma, "state") or _has_event_polarity(lemma, reg):
        return lemma
    return None


def _is_relational_clause(text: str, reg: Registry) -> bool:
    """True when `text` carries a comparative/ratio marker: a word rooted
    in the `comparative` category (more/fewer/less/older/younger — the
    SAME category `arithmetic/anchored-relation` and its age/ratio
    siblings gate on), the `multiplier` sense (twice/half — the ratio
    rules' `k` slot), or the `relational_marker`/`multiplier_marker`
    categories (shared relational markers —
    the clause-boundary words those same rules match on as grammatical
    skeleton). Tests category membership only, exactly like
    `clause_marker`/`clause_marker_prep` (core-english/categories/clauses.yaml) — never a Python word list. These clauses feed the
    relation/ratio synthesizers, which resolve one person's stated
    quantity against ANOTHER named person's — exactly the interaction our
    split newly makes reachable for pairs of people who previously never
    both got a fact at all (the train-diff wrong that first exposed this:
    two comparative clauses about the SAME two people, split, mis-resolved
    through arithmetic/anchored-relation + synth/relation). Scoping this
    increment to PLAIN quantity clauses only — deferring comparative
    conjuncts to the relation-family increments named in the brief's
    'overlaps_with' — keeps the blast radius to the class actually
    described (two or more plain "NAME has N ITEM" clauses)."""
    for word in text.split():
        fold = word.lower().rstrip(",.;:")
        for category in (
            "comparative",
            "multiplier",
            "relational_marker",
            "multiplier_marker",
        ):
            if reg.word_in_category(fold, category):
                return True
    return False


def _has_finite_verb(text: str, reg: Registry) -> bool:
    """Does `text` contain its OWN registered state/event-polarity verb
    anywhere? Confirms a candidate HEAD (the text before a boundary) is
    already a complete clause in its own right — not a bare compound-
    subject fragment ('Callum' in 'Callum and Soraya paint 12 fences over
    the weekend', where the verb belongs to BOTH names and there is no
    clause boundary there at all, only a conjoined SUBJECT). Scans every
    word (not just a leading window) because the head can be arbitrarily
    long by the time later boundaries are considered."""
    from .patterns import is_finite_verb_form

    for word in text.split():
        fold = word.lower().rstrip(",.;:")
        entry = reg.lexicon.get(fold)
        if entry is None or "verb" not in entry.senses:
            continue
        lemma = reg.verb_lemmas.get(fold, fold)
        if not is_finite_verb_form(fold, lemma, reg):
            continue
        if reg.word_in_category(lemma, "state") or _has_event_polarity(lemma, reg):
            return True
    return False


_NEW_CLAUSE_WINDOW = 8  # words scanned after a boundary — enough for a
# subject (possibly a small compound: 'Ann and Cate'), its verb, and its
# own number, without reaching into a wholly separate later clause.


def _looks_like_new_clause(clause_text: str, reg: Registry) -> bool:
    """Structural gate for `_split_conjoined_clauses`: does `clause_text`
    (a fixed-size word window starting right after a candidate boundary,
    deliberately NOT truncated at the next comma/'and' — see the docstring
    below) open with a NAME subject (possibly a small compound, 'Ann and
    Cate') reaching a finite state/event verb with NOTHING else between
    (`_clause_finite_verb`), and state its own digit? Only then is this a
    genuinely conjoined FULL CLAUSE (own subject) rather than a same-
    subject NP conjunction ('Tom has 3 apples and 5 pears' — no new
    subject here, already the increment 11/35/45 walker's job), a
    subordinate/relative clause (no comma/'and'-introduced subject to
    find in the first place), or a dangling compound-OBJECT tail."""
    words = clause_text.split()
    if len(words) < 3:
        return False
    if _clause_finite_verb(words, reg) is None:
        return False
    return any(ch.isdigit() for ch in clause_text)


def _complete_declared_fact_clause(
    text: str, reg: Registry, *, independent_only: bool = True, after_contrast: bool = False
) -> bool:
    """Check a whole reading, or require opt-in when licensing a split side."""
    from .patterns import SKIPPABLE_SENSES, run_rules

    scoped = reg.independent_clause_registry if independent_only else reg
    if not scoped.rules:
        return False
    reading = analyze(text.strip().rstrip(',;:.') + '.', reg, tracing=False)
    content = {u.uid for u in reading.units if u.sense() not in SKIPPABLE_SENSES}
    if not content:
        return False

    def complete():
        return any(
            result.facts and content.issubset(result.match.consumed)
            and not (after_contrast and result.match.rule.requires_contrast_host)
            for result in run_rules(reading, scoped, 'read')
        )

    # Construction-local links can resolve their own pronouns. Try those
    # before introducing disposable targets for genuinely external references;
    # a fabricated identity must not conflict with a grammar-declared binding.
    if complete():
        return True
    # Let a locally bound possessive follow its subject before assigning
    # independent placeholders to the remaining external pronouns.
    _probe_unresolved_references(reading, subject_only=True)
    if complete():
        return True
    _probe_unresolved_references(reading)
    return complete()


def _split_declared_coordinate_clauses(sentence: str, reg: Registry) -> list[str]:
    """Split only a complete coordination of independently declared clauses.

    Unlike a subject/verb heuristic, both sides must have complete read
    grammars. Shared subjects, list objects and embedded clauses remain whole.
    Reference probes establish surface shape only; the document still binds
    and validates the actual antecedents after routing.
    """
    def eligible(boundary):
        word = boundary.group('word')
        return (word is None or reg.word_in_category(word.casefold(), "holder_list_conjunction")
                or reg.word_in_category(word.casefold(), "contrastive_conjunction"))

    if not any(eligible(boundary) for boundary in _DECLARED_CLAUSE_BOUNDARY.finditer(sentence)):
        return [sentence]
    cache = {}

    def split(body):
        body = body.strip().rstrip(',;:.').strip()
        if body in cache:
            return cache[body]
        if _complete_declared_fact_clause(body, reg):
            cache[body] = [body + '.']
            return cache[body]
        cache[body] = None
        # Prefer the longest complete grammar, including any locally
        # governed partitive, promotion or purpose clause.
        for boundary in reversed(list(_DECLARED_CLAUSE_BOUNDARY.finditer(body))):
            if not eligible(boundary):
                continue
            left = body[:boundary.start()].strip().rstrip(',;:')
            right = body[boundary.end():].strip()
            if not left or not right or not _complete_declared_fact_clause(left, reg):
                continue
            rest = split(right)
            if rest:
                # Contrast can itself be a constituent of a comparison. A
                # complete relation owns its local bindings before we promote
                # either side to an independent discourse event.
                word = boundary.group("word")
                if word and reg.word_in_category(word.casefold(), "contrastive_conjunction"):
                    if (_complete_declared_fact_clause(body, reg, independent_only=False)
                            or not _complete_declared_fact_clause(rest[0], reg, after_contrast=True)):
                        return None
                cache[body] = [left + '.', *rest]
                return cache[body]
        return None

    return split(sentence) or [sentence]


def _split_leading_temporal_premise(sentence: str, reg: Registry) -> list[str]:
    """Split a fronted finite temporal subordinate clause from its main clause.

    "After Tom bought 5 books, he read 2 books." -> ["Tom bought 5 books.",
    "he read 2 books."]. Strictly gated so gerunds ("After downloading 35
    brochures, ..."), PP openers ("After 3 hours, ..."), relational clauses,
    and any sentence already matched by a declared read rule remain untouched.
    """
    body = sentence.strip()
    if not body or "," not in body:
        return [sentence]
    parts = body.split(None, 1)
    if len(parts) < 2:
        return [sentence]
    first_word = parts[0].strip("\"'(")
    if not reg.word_in_category(first_word.lower(), "temporal_subordinator_conjunction") or not any(
        reg.word_in_category(first_word.lower(), category)
        for category in ("temporal_before_preposition", "temporal_after_conjunction")
    ):
        return [sentence]
    whole = analyze(sentence, reg, tracing=False)
    if not whole.units or whole.units[0].sense() != "conjunction":
        return [sentence]
    from .patterns import run_rules
    if run_rules(whole, reg, "read"):
        return [sentence]
    trailing = ""
    if body.endswith("."):
        body, trailing = body[:-1], "."
    comma_idx = body.find(",")
    if comma_idx <= len(parts[0]):
        return [sentence]
    left = body[len(parts[0]):comma_idx].strip()
    right = body[comma_idx + 1:].strip()
    if not left or not right:
        return [sentence]
    left_reading = analyze(left, reg, tracing=False)
    right_reading = analyze(right, reg, tracing=False)
    if not all(any(u.features.get("value_kind") == "count" for u in side_r.units)
               for side_r in (left_reading, right_reading)):
        return [sentence]
    right_first = right.split(None, 1)[0]
    if _is_conjunction_word(right_first, reg) or _has_ask_cue_sense(right_first, reg):
        return [sentence]
    if _is_relational_clause(left, reg) or _is_relational_clause(right, reg):
        return [sentence]
    from .patterns import is_finite_verb_form

    def _has_any_finite_verb(side_r: Reading) -> bool:
        for u in side_r.units:
            if u.sense() != "verb":
                continue
            fold = u.features.get("fold", "")
            lemma = reg.verb_lemmas.get(fold, u.features.get("lemma", fold))
            if is_finite_verb_form(fold, lemma, reg):
                return True
        return False

    if not _has_any_finite_verb(left_reading) or not _has_any_finite_verb(right_reading):
        return [sentence]
    return [left + ".", right + trailing]


def _split_conjoined_clauses(sentence: str, reg: Registry) -> list[str]:
    """'Nadia has 17 stickers, Owen has 29 stickers and Farah has 8
    stickers.' — a premise sentence coordinating multiple FULL clauses at
    the top level, each with its own NAME subject, currently folds only
    the FIRST clause (the verb->dobj obligation binds once per sentence).
    Sibling of `_split_leading_clause`/`_split_trailing_clause` above:
    same 'find the boundary, promote what follows' shape, but scanning
    every top-level comma/coordinator boundary in a PREMISE and testing
    each candidate remainder with `_looks_like_new_clause` instead of an
    ask-cue sense. `_CLAUSE_BOUNDARY` matches every plain word so the
    loop can test candidates by SENSE (`_is_conjunction_word`, mirroring
    `_has_ask_cue_sense`) rather than hardcoding the literal 'and' —
    constitution rule 1, zero words enumerated in this module. Declines
    (returns `[sentence]` unchanged) wherever no
    boundary's remainder carries its own subject+verb+digit — protecting
    relative clauses, complementizer clauses, and same-subject NP
    conjunctions (learn.py's own conjunct walkers, increments 11/35/45)
    from ever being double-split here. MUST NOT touch
    `_conjoined_purchase_items`/`_is_rate` — this is a purely textual
    pre-split that runs before any of that fold machinery sees the text.

    Critically, a boundary only splits when the HEAD accumulated so far
    (`_has_finite_verb`) is ALREADY a complete clause on its own — this is
    what tells 'Nadia has 17 stickers, Owen has 29 stickers' (head 'Nadia
    has 17 stickers' — a complete clause; split) apart from 'Callum and
    Soraya paint 12 fences over the weekend' (head 'Callum' — a bare
    name, no verb of its own; the 'and' here conjoins a compound SUBJECT,
    not two clauses, so it must not split).

    The candidate remainder is checked over a fixed word WINDOW
    (`_NEW_CLAUSE_WINDOW`), never truncated at the very next boundary —
    'Idris and Wren pack 50% of their boxes and Talon and Yusuf pack 75%
    of the boxes' has a boundary right after 'Talon', but 'Talon' alone is
    not a clause (it is half of the compound subject 'Talon and Yusuf');
    reading only up to that next boundary would hide the verb 'pack' that
    makes 'Talon and Yusuf pack 75%...' a genuine new clause, and the
    boundary scan would then wrongly keep extending the FIRST clause's
    head to swallow the dangling name.

    Neither side of an accepted boundary may be a comparative/ratio
    clause (`_is_relational_clause`) — see that function's docstring for
    why this fold is scoped to plain quantity statements only."""
    body = sentence.strip()
    if not body:
        return [sentence]
    first_tok = body.split(None, 1)[0].strip("\"'(").lower()
    if first_tok and (
        reg.word_in_category(first_tok, "conditional_subordinator")
        or reg.word_in_category(first_tok, "conditional_preposition")
        or reg.word_in_category(first_tok, "conditional_adjective")
        or reg.word_in_category(first_tok, "disjunctive_correlative")
        or reg.word_in_category(first_tok, "disjunctive_correlative_adj")
    ):
        return [sentence]
    trailing = ""
    if body.endswith("."):
        body, trailing = body[:-1], "."
    matches = list(_CLAUSE_BOUNDARY.finditer(body))
    if not matches:
        return [sentence]
    if any(
        (w := m.group("word")) is not None
        and reg.word_in_category(w.lower(), "disjunctive_conjunction")
        and _has_finite_verb(body[:m.start()].strip(), reg)
        and _has_finite_verb(body[m.end():].strip(), reg)
        for m in matches
    ):
        return [sentence]
    clauses: list[str] = []
    cursor = 0
    for m in matches:
        word = m.group("word")
        if word is not None and (
            not _is_conjunction_word(word, reg)
            or reg.word_in_category(word.lower(), "conditional_subordinator")
            or reg.word_in_category(word.lower(), "disjunctive_conjunction")
        ):
            continue  # a plain word, subordinator, or disjunction — not a conjunctive split boundary
        boundary_start = m.start()
        clause_start = m.end()
        head = body[cursor:boundary_start].strip()
        if not head or not _has_finite_verb(head, reg):
            continue  # head isn't a standalone clause yet — e.g. a bare
            # compound-subject fragment; keep accumulating, don't split
        if _is_relational_clause(head, reg):
            continue
        window = " ".join(body[clause_start:].split()[:_NEW_CLAUSE_WINDOW])
        if not _looks_like_new_clause(window, reg) or _is_relational_clause(
            window, reg
        ):
            continue
        clauses.append(head)
        cursor = clause_start
    tail = body[cursor:].strip()
    if tail and clauses:
        clauses.append(tail)
    if len(clauses) < 2:
        return _split_declared_coordinate_clauses(sentence, reg)
    # A full grammar can bind the later clause to a local antecedent.
    # Preserve those bindings before the independent-name heuristic
    # promotes a new subject and loses the source of a partitive.
    if _complete_declared_fact_clause(body, reg):
        return [sentence]
    declared = _split_declared_coordinate_clauses(sentence, reg)
    return declared if len(declared) > 1 else [c + trailing for c in clauses]


def _split_fused_premise_question(
    fused: str, reg: Registry
) -> tuple[str | None, str]:
    """Recover a missing terminal boundary between one premise and its ask.

    Some sources concatenate ``<premise> <Question?>`` without punctuation
    after the premise. Capitalization only proposes a boundary; it never
    licenses one. The left side must be wholly consumed by one fact-emitting
    read rule, and the right side wholly consumed by one ask rule. This
    two-sided grammar proof prevents an ask that merely floats to a later
    substring—or a premise rule that reads only a fragment—from manufacturing
    a document boundary.

    The rule and ask vocabularies remain pack-owned. This function compares
    only structural match coverage and therefore introduces no word list in
    the kernel.
    """
    if not fused.rstrip().endswith("?"):
        return None, fused
    first = fused.split()[0] if fused.split() else ""
    first_entry = reg.lexicon.get(first.lower().rstrip(",?"))
    if _has_ask_cue_sense(first, reg) or (
        first_entry is not None and "verb" in first_entry.senses
    ):
        # Ordinary questions overwhelmingly declare themselves at token 0.
        # A registered leading verb covers inverted questions such as
        # copular "Is ...?", whose `is` sense is structural `verb` rather
        # than one of ASK_CUE_SENSES. Fused inputs instead begin with their
        # premise subject/quantifier, so they proceed to the two-sided proof.
        return None, fused

    # Local import avoids making the tokenizer/document entry point depend on
    # the pattern module during engine import. The same functions are imported
    # lazily by solve() for ordinary ask matching below.
    from .patterns import SKIPPABLE_SENSES, match_ask, run_rules

    def meaningful_uids(reading: Reading) -> set[int]:
        return {
            unit.uid
            for unit in reading.units
            if unit.sense() not in SKIPPABLE_SENSES
        }

    # A question already consumed end-to-end has no missing boundary. Besides
    # preserving its interpretation, this fast path avoids probing capitalized
    # names inside the overwhelmingly common correctly punctuated question.
    whole = analyze(fused, reg, tracing=False)
    whole_ask = match_ask(whole, reg)
    if whole_ask is not None and meaningful_uids(whole).issubset(
        whole_ask[2].consumed
    ):
        return None, fused

    # The capital is the only surface evidence that punctuation was omitted.
    # The grammar proofs below carry the semantic load.
    for boundary in list(re.finditer(r"\S+", fused))[1:]:
        token = boundary.group()
        if not token[:1].isupper() and not fused[:boundary.start()].rstrip().endswith((',', ';', ':')):
            continue
        head = fused[: boundary.start()].strip().rstrip(',;:').strip()
        tail = fused[boundary.start() :].strip()
        if len(head.split()) < 3 or len(tail.split()) < 3:
            continue

        question = analyze(tail, reg, tracing=False)
        ask = match_ask(question, reg)
        if ask is None or not meaningful_uids(question).issubset(ask[2].consumed):
            if not _is_complete_declared_ask(tail, reg):
                continue

        premise = analyze(head, reg, tracing=False)
        content = meaningful_uids(premise)
        exact_fact_rule = any(
            result.facts and content.issubset(result.match.consumed)
            for result in run_rules(premise, reg, "read")
        )
        if not exact_fact_rule:
            if not _complete_declared_fact_clause(head, reg):
                clauses = _split_declared_coordinate_clauses(head, reg)
                if len(clauses) < 2 or not all(_complete_declared_fact_clause(c, reg) for c in clauses):
                    continue

        promoted = head.rstrip(",;:").rstrip().rstrip(".") + "."
        return promoted, tail
    return None, fused


def _is_declared_question_assumption(
    sentence: str,
    reg: Registry | None,
    *,
    probe_references: bool = False,
    retained: bool = False,
) -> bool:
    """Whether one complete read rule licenses detached question scope."""
    if reg is None:
        return False

    licensed = _licensed_clauses(sentence, reg, probe_references)
    return len(licensed) == 1 and (not retained or licensed[0].question_assumption == "retained")


def _licensed_clauses(sentence, reg, probe_references=True, *, host=None):
    from .patterns import SKIPPABLE_SENSES, run_rules

    reading = analyze(sentence, reg, tracing=False)
    if host:
        from .question_evidence import bind_attached_subject
        bind_attached_subject(reading, host, reg)
    if probe_references:
        _probe_unresolved_references(reading)
    meaningful = {
        unit.uid
        for unit in reading.units
        if unit.sense() not in SKIPPABLE_SENSES
    }
    return [
        result.match.rule
        for result in run_rules(reading, reg, "read")
        if result.match.rule.question_assumption
        and result.facts
        and meaningful.issubset(result.match.consumed)
    ]


def _retained_frame(question: str, reg: Registry) -> tuple[str, str] | None:
    """Split only at a unique boundary owned on both sides.

    Commas inside a list belong to its grammar. A complete ask with its
    own introductory adjunct takes priority over any detached reading.
    """
    if (not reg.has_retained_introduction(question)
            or _is_complete_declared_ask(question, reg)):
        return None
    splits = []
    for delimiter in re.finditer(",", question):
        premise, ask = question[:delimiter.start()].strip(), question[delimiter.end():].strip()
        if (premise and ask and _is_complete_declared_ask(ask, reg)
                and _is_declared_question_assumption(premise + ".", reg, retained=True)):
            splits.append((premise + ".", ask))
    return splits[0] if len(splits) == 1 else None


def _question_suffix(question, reg):
    """Try one compatible full attachment, including a coordinated body.

    Cache only structural results within this question/registry. The actual
    document must prove the same reader and bind its participants anew.
    Return None for legacy routing, () to preserve a complete construction.
    """
    from .patterns import match_ask

    if not question.endswith(("?", ".")):
        return None
    relative = " if " not in question.lower()
    if relative:
        # Like conditional "if", this is grammatical skeleton. A relative
        # subject must also be the complementizer in the actual reading.
        if " that " in question.lower():
            boundaries = list(re.finditer(r"(?i)(?<=\s)that(?=\s)", question))
            retained_suffix = False
        else:
            retained_intros = sorted(reg.retained_introductions, key=lambda w: (-len(w), w))
            if not retained_intros:
                return None
            pattern = r"(?i)(?<=\s)(?:" + "|".join(re.escape(w) for w in retained_intros) + r")(?=\s)"
            boundaries = list(re.finditer(pattern, question))
            if not boundaries:
                return None
            retained_suffix = True
    else:
        boundaries = list(re.finditer(r"(?i)\s+if\s+", question))
        retained_suffix = False
    reading = analyze(question, reg, tracing=False)
    whole = match_ask(reading, reg)
    if _structural_ask(question, reg, reading=reading, matched=whole):
        return ()
    # A prefix-only formula reader may accept free parameters. A complete
    # subject-bearing grammar can instead require a typed measurement clause.
    protected = False
    if whole and any(c.dimensions for c in whole[0].local_evidence):
        quantity = whole[1].get("quantity", "").strip()
        protected = (quantity in reg.quantity_formulas
                     and reg.quantity_formula_scopes.get(quantity, "question") == "question")
    fallback = () if (protected or (relative and not retained_suffix)) else None
    if len(boundaries) != 1:
        return fallback
    boundary, = boundaries
    core = question[:boundary.start()].rstrip(", ") + question[-1]
    host_reading = analyze(core, reg, tracing=False)
    selected = match_ask(host_reading, reg)
    host = _structural_ask(core, reg, reading=host_reading, matched=selected)
    if not host or ((relative and not retained_suffix) or protected or question.endswith(".")) and not host.question_subject:
        return fallback
    # Keep a relative subject or retained introducer inside the source span of its predicate.
    body = question[boundary.start() if relative else boundary.end():-1].strip()
    if not body or not body[-1].isalnum():
        return ()
    if retained_suffix:
        rules = [r for r in _licensed_clauses(body + ".", reg, probe_references=True)
                 if r.question_assumption == "retained"]
        if len(rules) == 1:
            return core, [(body + ".", rules[0].id)]
        return None
    consumer = host.resolves.get("consumer")
    cache = {}

    def license(text):
        if text not in cache:
            cache[text] = _licensed_clauses(text, reg, host=selected if host.question_subject else None)
        return cache[text]

    whole = body + "."
    parts = _split_conjoined_clauses(whole, reg)
    candidates = []
    for sequence in ([whole], parts) if len(parts) > 1 else ([whole],):
        if len(sequence) > 3:
            return ()
        rules = [license(part) for part in sequence]
        if all(len(group) == 1 and consumer in group[0].question_consumers for group in rules):
            candidates.append((core, [(part, group[0].id) for part, group in zip(sequence, rules)]))
    if len(candidates) == 1:
        return candidates[0]
    # Never use the permissive numerical fallback to evade a declared scope.
    if relative or host.question_subject or candidates or any(r.question_consumers for group in cache.values() for r in group):
        return ()
    return None


def _split_question_scoped(
    text: str,
    reg: Registry | None = None,
    *, attached=None, operands=None, typed=True,
) -> tuple[list[tuple[str, bool]], str | None]:
    """Split a document while retaining question-local premise scope.

    The boolean beside each premise is true only for a clause introduced by
    the current question's conditional or declared assumption frame. Temporal and fused
    premise recovery remain asserted: they describe source-text boundaries,
    not a hypothetical context.
    """
    sentences = split_sentences(
        text,
        reg.category_members.get("person_title", ()) if reg else (),
        reg.category_members.get("dotted_initialism", ()) if reg else (),
    )
    if not sentences:
        return [], None
    last = sentences[-1]
    if typed and reg and reg.notation:
        from .operands import request, statement

        if operands is None:
            operands = {}
        cursor = 0
        for index, sentence in enumerate(sentences):
            start = text.find(sentence, cursor)
            if start < 0:
                continue  # An abbreviation was normalised by the splitter.
            cursor = start + len(sentence)
            entry = statement(sentence, reg)
            if entry:
                operands[index] = entry.shifted(start)
        # Contextual forms cannot displace an ordinary host simply because
        # it follows a sentence. They must have an actual operand in scope.
        last_index = len(sentences) - 1
        if last_index not in operands and not any(s.endswith("?") for s in sentences[:-1]):
            entries, host = request(last, reg, context=frozenset(p.kind for p in operands.values()))
            if host and (not last_index or operands or entries):
                offset = text.rfind(last)
                if offset >= 0:
                    operands[-1] = host.shifted(offset)
                    premises = [(s, False) for s in sentences[:-1]]
                    for entry in entries:
                        operands[len(premises)] = entry.shifted(offset)
                        premises.append((last[entry.start:entry.end], True))
                    return premises, last[host.start:host.end]
        elif last_index in operands:
            return [(s, False) for s in sentences], None
    words = last.split()
    first_word = words[0] if words else ""
    is_question = last.endswith("?") or (
        reg is not None and _has_ask_cue_sense(first_word, reg)
    )
    if reg and (frame := _retained_frame(last, reg)):
        premise, ask = frame
        return [*((s, False) for s in sentences[:-1]), (premise, True)], ask
    # "If she worked 50 hours, calculate her total income." — no question
    # mark, no leading cue, but the post-comma part leads with one
    if not is_question and reg is not None and _leading_assumption_marker(last, reg):
        clause, rest = _split_leading_clause(last, reg)
        is_question = clause is not None
    # same shape, for a pack-registered temporal marker ("When she finds 4
    # shells, calculate her total.") instead of the literal 'if'
    if not is_question and reg is not None and _leading_temporal_marker(last, reg):
        clause, rest = _split_leading_temporal_clause(last, reg)
        is_question = clause is not None
    if not is_question:
        return [(sentence, False) for sentence in sentences], None
    premises = [(sentence, False) for sentence in sentences[:-1]]
    # A deliberately detached antecedent immediately before one question:
    # "If P. Which ...?" Adjacency supplies the only possible consequent, but
    # it is not sufficient by itself: the stripped clause must be consumed
    # end-to-end by exactly one rule that explicitly opts into question scope.
    # This keeps ordinary logical conditionals in the asserted document.
    marker = _leading_assumption_marker(premises[-1][0], reg) if premises else None
    if marker is not None:
        detached = premises[-1][0][len(marker):].strip()
        detached = detached.rstrip(".").strip()
        if detached and _is_declared_question_assumption(detached + ".", reg, probe_references=True):
            premises[-1] = (detached + ".", True)
    elif (reg and premises and reg.has_retained_introduction(premises[-1][0])
          and _is_declared_question_assumption(premises[-1][0], reg, retained=True)
          and _is_complete_declared_ask(last, reg)):
        return [*premises[:-1], (premises[-1][0], True)], last
    if reg is not None:
        clause, last = _split_leading_clause(last, reg)
        assumption = clause is not None
        if clause is None:
            clause, last = _split_leading_temporal_clause(last, reg)
            assumption = False
        suffix = _question_suffix(last, reg)
        if suffix:
            if clause is not None:
                premises.append((clause, assumption))
            last, clauses = suffix
            if attached is not None:
                attached.extend(reader for _, reader in clauses)
            return premises + [(part, True) for part, _ in clauses], last
        if clause is None and suffix is None:
            clause, last = _split_trailing_clause(last, reg)
            assumption = clause is not None
        if clause is None:
            clause, last = _split_fused_premise_question(last, reg)
            assumption = False
        if clause is not None:
            premises = premises + [(clause, assumption)]
    return premises, last


def split_question(text: str, reg: Registry | None = None) -> tuple[list[str], str | None]:
    """Public compatibility surface: premise text plus trailing question."""
    premises, question = _split_question_scoped(text, reg)
    return [premise for premise, _assumption in premises], question


def solve(
    text: str,
    reg: Registry,
    tracing: bool = True,
    interpretation: str | None = None,
    reference_year: int | None = None,
    *, premise_readings: dict[str, str] | None = None, reference_date: date | None = None,
    retain_ask: bool = False,
) -> Result:
    """Read `text` and answer it.

    `tracing=False` skips snapshotting the reversible feature diffs in every
    Decision. Only the designer (`engine.trace`) and `Reading.undo` read those;
    a bench run does not, and the snapshotting is 61% of its wall-clock.

    It also skips the deictic journal, for the same reason and with the same effect:
    `deixis.resolve` takes the silent path when handed None, so bench pays nothing.
    """
    from .assumptions import apply_policy, prior_selection

    choice = interpretation
    interpretation = prior_selection(choice)
    if reference_date is not None:
        if reference_year not in (None, reference_date.year):
            raise ValueError("the reference year conflicts with the story date")
        reference_year = reference_date.year
    # Give typed readers the original spans first. Only the ordinary lexical
    # fallback needs a plain transcription. Never rewrite a quoted payload.
    attached = []
    operands = {}
    if not reg.notation:
        text = normalize_math(text)
    scoped_premises, question_text = _split_question_scoped(
        text, reg, attached=attached, operands=operands
    )
    if reg.notation and not operands and (plain := normalize_math(text)) != text:
        text = plain
        attached.clear()
        scoped_premises, question_text = _split_question_scoped(
            text, reg, attached=attached, operands=operands, typed=False
        )
    premise_texts = [text for text, _assumption in scoped_premises]
    expanded_premises: list[tuple[str, bool]] = []
    ordering = []
    expanded_operands = {}
    for index, (premise_text, assumption) in enumerate(scoped_premises):
        if index in operands:
            expanded_operands[len(expanded_premises)] = operands[index]
            expanded_premises.append((premise_text, assumption))
            continue
        if index >= len(scoped_premises) - len(attached):
            expanded_premises.append((premise_text, True))
            continue
        parts = _split_leading_temporal_premise(premise_text, reg)
        start = len(expanded_premises)
        for temporal_clause in parts:
            expanded_premises.extend(
                (clause, assumption)
                for clause in _split_conjoined_clauses(temporal_clause, reg)
            )
        if len(parts) == 2:
            if len(expanded_premises) != start + 2:
                # An ambiguous attachment cannot order additional conjuncts.
                expanded_premises[start:] = [(premise_text, assumption)]
                continue
            marker = premise_text.split()[0].strip("\"'(").casefold()
            reverse = reg.word_in_category(marker, "temporal_before_preposition")
            ordering.append((start + int(reverse), start + int(not reverse), marker))
    expanded_premise_texts = [text for text, _assumption in expanded_premises]
    premises = [
        analyze(
            sentence,
            reg,
            sentence_index=i,
            tracing=tracing,
            assumption=assumption, operand=expanded_operands.get(i), source=text,
        )
        for i, (sentence, assumption) in enumerate(expanded_premises)
    ]
    question = (analyze(question_text, reg, sentence_index=len(premises), tracing=tracing,
                        operand=operands.get(-1), source=text, as_question=True)
                if question_text is not None else None)
    if question and question.calculation:
        for reading in premises:
            if reading.assumption and reading.operand_span:
                reading.question_host = question
    for reading, reader in zip(premises[len(premises) - len(attached):], attached):
        reading.question_host = question
        reading.attachment_reader = reader
    journal = deixis.Journal() if tracing else None
    if reg.notation and operands:
        from .notation_participants import bind_participants
        bind_participants(premises, question, reg, journal)
    # Only one same-sentence preposed condition may look forward to
    # the governing noun. Never look back from a question into a story
    # sentence to fill a missing argument, or override prior discourse.
    leading = (not attached and len(premises) == 1 and premises[0].assumption
               and premises[0].units and premises[0].units[0].sense() == "pronoun"
               and reg.unit_in_category(premises[0].units[0], "nonpersonal_subject_pronoun")
               and _leading_assumption_marker(text, reg))
    if (attached or leading) and question is not None:
        from .patterns import match_ask
        from .question_evidence import bind_attached_subject
        selected = match_ask(question, reg)
        if leading and selected and selected[0].question_subject and _structural_ask(
                question.text, reg, reading=question, matched=selected):
            rules = _licensed_clauses(premises[0].text, reg, probe_references=False, host=selected)
            if (len(rules) == 1 and rules[0] in reg.subject_premises
                    and selected[1].get("consumer") in rules[0].question_consumers):
                premises[0].attachment_reader = rules[0].id
        for reading in premises:
            if reading.attachment_reader:
                bind_attached_subject(reading, selected, reg, journal, host=question)
    allowed_origo_roles = origo_roles_in_text(question_text, reg)
    doc = run_document(premises, reg, journal=journal, premise_readings=premise_readings,
                       reference_date=reference_date, allowed_origo_roles=allowed_origo_roles)

    if ordering:
        # Keep textual indices for anaphora, provenance and the original
        # subject. Only projections use the narrated chronological order.
        from .event_evidence import event_id
        from .model import Before, Provenance

        doc.log.clause_order = tuple((a, b) for a, b, _ in ordering)
        for earlier, later in doc.log.clause_order:
            indices = (earlier, later)
            predicates = [[u for u in premises[i].units if u.sense() == "verb"] for i in indices]
            if all(len(heads) == 1 for heads in predicates):
                doc.store.admit(Before(
                    provenance=Provenance(source="inference/clause-order", sentence=later,
                                          assumption=premises[later].assumption),
                    earlier=event_id(earlier, predicates[0][0].uid),
                    later=event_id(later, predicates[1][0].uid),
                ))

    if question_text is None:
        result = Result(
            Answer("decline", None, "no question found"),
            premises, None, doc.store, doc.log,
        )
        result.document = doc
        return result

    question.calendar = doc.calendar
    # Standalone fragments remain inspectable. An intervening sentence
    # or an incomplete question cannot turn one into an asserted premise.
    if any(not reading.assumption
           and reg.has_retained_introduction(reading.text)
           and any(hit.match.rule.question_assumption == "retained"
                   for hit in doc.rule_results.get(reading.sentence_index, ()))
           for reading in premises):
        return Result(Answer("decline", None, "a question frame needs one adjacent complete ask"),
                      premises, question, doc.store, doc.log, document=doc)
    context = doc.calendar.context
    context.query = question.text
    context.interpretation = interpretation
    context.pending = None
    from .patterns import match_ask as _match_ask, resolution_templates

    # An ask may need its personal arguments resolved before its structural
    # captures are recognizable. Hold potential expletives for one pass only.
    # A completed construction, never the spelling, owns a reservation.
    def reserved_units(selected):
        if selected is None:
            return ()
        form, _, match = selected
        names = reg.structural_question_pronouns.get((form.id, form.question_form), ())
        return tuple(match.slots[name] for name in names if name in match.slots)

    reserved = deferred = ()
    if reg.structural_question_pronouns and any(u.sense() == "pronoun" for u in question.units):
        preliminary = _match_ask(question, reg, store=doc.store)
        reserved = reserved_units(preliminary)
        if preliminary is None:
            deferred = tuple(
                u for u in question.units if u.sense() == "pronoun"
                and u.features["fold"] in reg.expletive_forms
            )
    discourse = [p for p in premises if p.question_host is None] + [question]
    options = dict(
        journal=journal,
        reg=reg,
        allowed_origo_roles=allowed_origo_roles,
        plural_group_sentence=question.sentence_index,
        question_store=doc.store,
        group_scopes=tuple(doc.group_readings.values()),
        group_entities=frozenset(
            entity
            for fact in doc.store.facts
            for entity in (
                (
                    fact.subject,
                    *(fact.standard_members or (fact.standard,)),
                )
                if isinstance(fact, Relation)
                else (getattr(fact, "entity", None),)
            )
            if isinstance(entity, str) and entity
        ),
        relation_sentences=frozenset(
            relation.provenance.sentence
            for relation in doc.store.by_kind(Relation)
        ),
    )
    changed = _bind_discourse(discourse, structural_pronouns=reserved + deferred, **options)
    if deferred:
        if question.sentence_index in changed:
            reserved = reserved_units(_match_ask(question, reg, store=doc.store))
        released = tuple(u for u in deferred if all(u is not r for r in reserved))
        if released:
            _bind_discourse(discourse, only_pronouns=released, **options)
    # only slots whose VALUE the consumer uses ({slot.value} templates)
    # count as read — matching "four-minute songs" as an item does NOT read
    # the four, and value accounting must still decline it
    bound = BoundAsk.bind(question, reg, doc.store)
    matched_ask = bound.selected
    from .question_evidence import bind_controls, bind_frame
    valid_controls = not matched_ask or bind_controls(question, matched_ask, reg, journal, doc)
    if matched_ask is not None:
        _satisfy_pattern_obligations(
            question,
            RuleMatchResult(match=matched_ask[2]),
            reg,
        )
        import re as _re

        resolve_templates = list(
            resolution_templates(matched_ask[0].resolves)
        )
        for alternative in matched_ask[0].interpretations:
            resolve_templates.extend(resolution_templates(alternative.resolves))
        value_slots = {
            m.group(1)
            for raw in resolve_templates
            for m in _re.finditer(r"\{(\w+)\.value\}", raw)
        }
        for slot_name, unit in matched_ask[2].slots.items():
            if isinstance(unit, tuple):
                if any("value" in u.features for u in unit):
                    from .temporal_scope import account_time, temporal_phrase
                    account_time(question, unit, temporal_phrase(unit, reg))
                continue
            if slot_name in value_slots:
                question.record(
                    "ask-consume", unit, {"pattern_consumed": True},
                    f"value consumed by ask {matched_ask[0].id}",
                )
    doc.log.reading_context = (reference_year, str(reference_date), sorted((premise_readings or {}).items()))
    if ordering:
        doc.log.reading_context += (tuple(ordering),)
    # The preliminary pronoun match is never eligible. If obligations or
    # accounting changed the reading, bind again before answer and guards.
    if not bound.current(question, reg, doc.store):
        bound = BoundAsk.bind(question, reg, doc.store)
    frame = question.question_frame = bind_frame(text, question, bound.selected, doc)
    failure = frame.failure if frame else ""
    if not valid_controls:
        failure = "a dependent clause conflicts with its governing participant"
    proposed = Answer("decline", None, failure) if failure else run_answer(
        question,
        doc.store,
        reg,
        doc.log,
        premises=premises,
        interpretation=interpretation,
        reference_year=reference_year,
        bound=bound,
    )
    if interpretation and interpretation.startswith("calendar-") and not context.chosen:
        proposed = Answer("decline", None, "the calendar interpretation no longer applies")
    elif not proposed.committed and not proposed.clarification and context.pending:
        proposed.clarification = context.clarify()
    elif not proposed.committed and not proposed.clarification and doc.nominal_choices and bound.selected:
        from .nominal_number import pending_reference
        proposed.clarification = pending_reference(doc, bound.selected[1], reg)
    if not proposed.committed and not proposed.clarification and bound.selected and doc.collection_choices:
        proposed.clarification = doc.log.collections.pending(bound.selected[1])
    veto = run_guards(
        premises, doc.consumed_uids, doc.log, reg, proposed, doc.store, question,
        # the clause pre-split erases its boundary word from the readings, so
        # the verdict fragment guard must be told it happened (guards.py
        # _check_verdict — a promoted disjunct reads as an asserted fact)
        clause_split=len(expanded_premise_texts) != len(premise_texts),
        bound=bound,
    )
    if veto is not None:
        proposed = Answer("decline", None, f"[{veto.guard}] {veto.reason}")
    if matched_ask is not None:
        from .collection_extent import explain_collection
        proposed = explain_collection(proposed, matched_ask[1], doc.store, doc.log, reg)
        proposed = apply_policy(proposed, matched_ask, premises, question, doc.store, reg, choice, doc.log)
        if doc.log.collections and proposed.assumptions:
            doc.log.collections.record_convention(proposed, matched_ask[1])
    if proposed.committed and matched_ask is not None:
        _record_question_roles(question, matched_ask)
    result = Result(proposed, premises, question, doc.store, doc.log, veto)
    result._reader = bound.selected[0].id if bound.selected else None
    if retain_ask:  # The ordinary result must not keep a registry alive.
        result._bound_ask = bound
    result.document = doc
    return result


def _record_question_roles(question, selected):
    """An established answer role can remove the need for discourse binding.

    Only a winning, guarded answer may license the match's projection.
    Keep the ordinary reference unset so no other reader can use the link.
    """
    from ..data.schemas import declared_match_tokens

    ask, _, match = selected
    for name, projected in match.slots.items():
        if not isinstance(projected, Unit) or not projected.features.get("actor_options"):
            continue
        token = declared_match_tokens(ask.match).get(name)
        if not token or not token.open_actor_of:
            continue
        original = question.unit(projected.uid)
        if original is projected or not original.features.get("actor_options"):
            continue
        target = next((o.target for o in projected.obligations()
                       if o.need == "refers" and isinstance(o.target, Unit)), None)
        if target is None or not any(u is target for _, u in original.features["actor_options"]):
            continue
        obligations = [Obligation(o.role, o.need, optional=True)
                       if o.need == "refers" and not o.met else o for o in original.obligations()]
        question.record("question-role", original,
                        {"obligations": obligations, "question_actor": target.surface},
                        f"{ask.id} identifies {target.surface} for this question only", rule_id=ask.id)


def diagnose(result: Result) -> dict:
    """The epistemic surface: why declined, what IS known, what would help."""
    kind = "answered"
    if not result.answer.committed and result.answer.kind != "verdict":
        unknown = [w for r in result.premises for w in r.unknown_words()]
        if result.question is not None:
            unknown += result.question.unknown_words()
        if unknown:
            kind = "unknown-word"
        elif any(u.features.get("ambiguous") for r in result.premises for u in r.units):
            kind = "ambiguous"
        elif result.store.collisions:
            kind = "conflict"
        else:
            kind = "insufficient"
    return {
        "answer": result.answer.value if result.answer.committed or result.answer.kind == "verdict" else None,
        "kind": kind,
        "reason": result.answer.reason,
        "default_assumptions": assumption_records(result.answer),
        **({"exact_value": result.answer.exact_value} if result.answer.exact_value else {}),
        **({"structured": result.answer.structured} if result.answer.structured else {}),
        "question_status": result.question_status(),
        **({"question_frame": result.question_frame.record()} if result.question_frame else {}),
        **({"clarification": {
            "prompt": result.answer.clarification.prompt,
            "selected": result.answer.clarification.selected,
            "options": [{"id": option.id, "label": option.label, "description": option.description}
                        for option in result.answer.clarification.options],
        }} if result.answer.clarification else {}),
        "known": [repr(f) for f in result.store.facts],
        "assumptions": [
            {"sentence": reading.sentence_index, "text": reading.text}
            for reading in result.assumptions
        ],
        "deficiencies": result.deficiencies(),
    }
