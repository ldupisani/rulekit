"""The document blackboard: multi-sentence texts, gap-driven re-parse rounds.

Round 0 parses every premise independently. Each later round supplies new
cross-sentence information (discourse referents now; providers and pack
activation later), re-derives facts for exactly the sentences whose gaps
that information can fill, rebuilds the store, and re-saturates. The loop
ends when a round changes nothing; a hard cap errors loudly.

Correctness choices: fact derivation per round is a pure recompute (the
store is rebuilt from scratch each round — no incremental patching to get
subtly wrong), and discourse binding is definitive-or-decline: ordinary
multi-name discourse remains ambiguous, while a question-local assumption
may establish one strictly nearer compatible antecedent; ties stay unmet.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from ..data.registry import Registry
from .evaluate import ArithmeticLog
from .temporal_scope import CalendarFrame, bind_observations
from .calendar_evidence import add_assertion, calendar_statement
from .calendar_choices import prepare_calendar
from .facts import FactStore
from .learn import learn
from .joint_totals import compatible_holding
from .measures import _resolve_measure_against
from . import deixis
from .model import (
    AccountEntry,
    AgeAtYear,
    AllocationRatio,
    Atom,
    VerbalRelation,
    BatchEvidence,
    BoundedActivityInquiry,
    Before,
    CommercialTerm,
    CollectionClaim,
    FractionQuantity,
    TotalityEvent,
    EventTime,
    GroupClaim,
    GroupTotal,
    Quantity,
    RegionEvidence,
    SpecificationEvidence,
    Relation,
    LocationConstraint,
    LocationConstraintViolation,
    Word,
    LocationEvent,
    Obligation,
    PATTERN,
    Provenance,
    Reading,
    Unit,
)
from .patterns import RuleMatchResult, is_referential_entity, match_ask, run_rules
from .saturate import saturate
from .nominal_number import NominalChoice, choose_reference, confirm_number, number_source
from .reference_identity import ReferenceIdentity, constrains, reference_from_unit
from .participant_scope import Pending, participant_links, reflexive_link, resolve_participants, visible_person_readings
from .reference_bindings import compatible_mentions, personal_antecedent, personal_form

MAX_ROUNDS = 6


@dataclass(frozen=True)
class Gap:
    sentence: int
    kind: str  # unknown-word | ambiguous-sense | unmet-obligation
    key: tuple

    def describe(self) -> str:
        if self.kind == "unknown-word":
            return f"sentence {self.sentence}: unknown word {self.key[0]!r}"
        if self.kind == "ambiguous-sense":
            return f"sentence {self.sentence}: {self.key[0]!r} is ambiguous"
        return f"sentence {self.sentence}: {self.key[0]!r} needs a {self.key[1]}"


@dataclass
class Document:
    readings: list[Reading]
    store: FactStore
    log: ArithmeticLog
    consumed_uids: dict[int, set[int]] = field(default_factory=dict)
    rounds: int = 0
    gaps: list[Gap] = field(default_factory=list)
    rule_results: dict[int, list[RuleMatchResult]] = field(default_factory=dict)
    premise_readings: dict[str, str] = field(default_factory=dict)
    calendar: CalendarFrame = field(default_factory=CalendarFrame)
    nominal_choices: dict[str, NominalChoice] = field(default_factory=dict)

    def competing_person(self, actor, pronoun, sentence, reg):
        """An embedded personal subject can refer beyond its local clause."""
        candidates = _discourse_candidates(self.readings, sentence, reg, pronoun)
        return any(
            ref != actor
            and not _only_geographic_location_mentions(ref, self.readings, sentence, reg)
            and not _only_prenominal_modifier_mentions(ref, self.readings, sentence, reg)
            for ref in candidates
        )

    @property
    def class_readings(self):
        # Keep repeated statements separately even when the fact store
        # deduplicates identical propositions or quarantines a conflict.
        return {decision.id: decision for results in self.rule_results.values()
                for row in results for fact in row.facts
                if (decision := fact.provenance.class_reading)}

    @property
    def group_readings(self):
        # A narrow and a broad pattern can agree on the same fixed total.
        # Retain one reading per occurrence, including repeated premises.
        readings = {}
        for results in self.rule_results.values():
            for row in results:
                for fact in row.facts:
                    if scope := fact.provenance.group_scope:
                        key = scope.id if scope.options else (scope.sentence, fact.key())
                        readings.setdefault(key, scope)
        return {scope.id: scope for scope in readings.values()}

    @property
    def retention_readings(self):
        return {scope.id: scope for results in self.rule_results.values()
                for row in results for fact in row.facts
                if (scope := fact.provenance.retention_scope)}

    @property
    def collection_choices(self):
        return self.log.collections.choices if self.log.collections else {}

    @property
    def reading_choices(self):
        links = self.retention_readings
        references = {link.reference.id: link.reference for link in links.values() if link.reference}
        groups = self.group_readings
        times = {s.time_choice.id: s.time_choice for s in (*groups.values(), *links.values()) if s.time_choice}
        reports = {s.reports.id: s.reports for s in links.values() if s.reports}
        calendar = self.calendar.context.readings if self.calendar.context else {}
        return self.class_readings | groups | links | references | times | reports | calendar | self.nominal_choices | self.collection_choices


def _satisfy_pattern_obligations(
    reading: Reading, result: RuleMatchResult, reg: Registry, journal: deixis.Journal | None = None
) -> None:
    """Apply only the reference/literal/need contracts of a matched rule."""

    from .reference_bindings import construction_references, project_references
    from .models.logic import Existential, Generic, Quantified, UnresolvedClassClaim
    from .patterns import class_subject_slots, location_restriction
    rule = result.match.rule
    if (liability := result.match.slots.get("liability")) and any(
        isinstance(f, AccountEntry) for f in result.facts
    ) and not liability.features.get("liability_reference"):
        reading.record("account-reference", liability, {"liability_reference": True},
                       "requires an account antecedent", rule_id=rule.id)
    # An observed specification can distinguish the observer from the
    # actor supplying its reference quantities. Only that occurrence is
    # subordinate. Retain the actor in the fact and in independent clauses.
    actor = result.match.slots.get("actor")
    if isinstance(actor, Unit) and actor.sense() == "noun" and any(
        isinstance(f, SpecificationEvidence) and f.entity and f.actor == reference_from_unit(actor).head
        and f.entity != f.actor for f in result.facts
    ):
        reading.record("observed-participant", actor, {"observation_actor": True},
                       "actor belongs to the reported observation", rule_id=rule.id)
    for inquiry in (f for f in result.facts if isinstance(f, BoundedActivityInquiry)):
        if inquiry.actor_ref != inquiry.seeker_ref:
            # Both people are foregrounded. A personal pronoun cannot
            # choose between them on the basis of name vs common noun.
            for unit in result.match.slots.values():
                if unit.sense() == "noun" and reference_from_unit(unit) == inquiry.seeker_ref:
                    reading.record("inquiry-participant", unit, {"discourse_participant": True},
                                   "the seeker is distinct from the possible actor", rule_id=rule.id)
    if (any(f.provenance.class_reading or f.provenance.group_scope or isinstance(f, (Generic, UnresolvedClassClaim, Existential, Quantified))
            for f in result.facts)
            or (getattr(rule, "resolves", None) or {}).get("consumer") in {
                "generic-verdict", "universal-verdict", "existential-verdict",
            }
            or any(o.resolves.get("consumer") == "generic-verdict" for o in getattr(rule, "interpretations", ()))):
        for fact in result.facts:
            if (scope := fact.provenance.group_scope) and scope.site and "place" in result.match.slots:
                reading.record("group-restriction", result.match.slots["place"], {"class_location": True},
                               "place belongs to this group activity", rule_id=rule.id)
            if (link := fact.provenance.retention_scope) and link.site and "destination" in result.match.slots:
                reading.record("group-restriction", result.match.slots["destination"], {"class_location": True},
                               "place belongs to this group outcome", rule_id=rule.id)
        for span in result.match.slots.values():
            if place := location_restriction(span, reg):
                reading.record("class-restriction", place[1], {"class_location": True},
                               "place restricted to this class statement", rule_id=rule.id)
    selected = set(getattr(result.match.rule, "disambiguates", ()))
    pending = ([token for seq in result.match.rule.match.values() for token in seq]
               if selected or any(isinstance(slot, tuple) for slot in result.match.slots.values()) else [])
    while pending:
        token = pending.pop()
        pending.extend(token.opt or ())
        if (token.enumeration_shared_unit or token.numeric_sequence) and (span := result.match.slots.get(token.slot)):
            target = PATTERN if token.numeric_sequence else span[-1]
            reason = ("numeric operand belongs to the complete sequence" if token.numeric_sequence
                      else "coordinated value uses the stated shared unit")
            for member in span:
                pending_needs = member.unmet()
                if member.sense() == "value" and any(ob.need == "quantifies" for ob in pending_needs):
                    bound = [Obligation(ob.role, ob.need, target, ob.optional)
                             if ob.need == "quantifies" and not ob.met else ob for ob in member.obligations()]
                    reading.record("pattern-bind", member, {"obligations": bound},
                                   reason, rule_id=result.match.rule.id)
        if token.slot not in selected or not token.cat:
            continue
        unit = result.match.slots.get(token.slot)
        root = reg.root_sense(token.cat)
        if not isinstance(unit, Unit) or root not in unit.senses():
            continue
        old_senses = set(unit.senses())
        changes: dict[str, object] = {
            "senses": [root],
            "sense": root,
            "ambiguous": False,
            "obligations": [
                ob for ob in unit.obligations()
                if ob.role == root or ob.role not in old_senses
            ],
        }
        fold = unit.features.get("fold", "")
        if root == "noun" and "verb" in old_senses:
            changes["lemma"] = reg.plural_to_singular.get(fold, fold)
        elif root in ("adjective", "preposition", "adverb") and "verb" in old_senses:
            changes["lemma"] = fold
        elif root == "verb" and "noun" in old_senses:
            changes["lemma"] = reg.verb_lemmas.get(fold, fold)
        reading.record(
            "pattern-select-sense", unit,
            changes,
            f"category {token.cat} in selected construction {result.match.rule.id}",
            rule_id=result.match.rule.id,
        )
    # A validated textual composition interprets its source as literal data,
    # not prose vocabulary. This is local to the accepted match: lowercase
    # components elsewhere remain unknown, and invalid layouts never arrive
    # here. Its components do not introduce discourse entities or carry prose
    # obligations; the TextValue fact retains their exact written content.
    for predicate in result.match.rule.where:
        spec = predicate.text_prefix_split
        if spec is None:
            continue
        literal = result.match.slots.get(spec.text)
        units = literal if isinstance(literal, tuple) else (literal,)
        for unit in units:
            if not isinstance(unit, Unit) or unit.features.get("literal_text"):
                continue
            reading.record(
                "pattern-literal-text", unit,
                {"unknown": False, "ambiguous": False, "literal_text": True,
                 "senses": ["literal"], "obligations": []},
                f"literal text validated by complete construction {result.match.rule.id}",
                rule_id=result.match.rule.id,
            )
    # The variable is identified by its complete local span. It never
    # supplies a named participant or a mutable discourse antecedent.
    match = result.match
    binders = dict(getattr(rule, "local_binders", {}))
    if any(f.provenance.class_reading or isinstance(f, Generic) for f in result.facts):
        for slot in class_subject_slots(rule):
            binders.setdefault(slot, ())
    for binder, names in binders.items():
        anchor = match.slots.get(binder)
        if not anchor:
            continue
        units = anchor if isinstance(anchor, tuple) else (anchor,)
        span = units[0].span[0], units[-1].span[1]
        key = (reading.sentence_index, match.rule.id, binder, span)
        referent = deixis.Referent("variable", key, sentence=reading.sentence_index, span=span)
        for unit in (*units, *(match.slots.get(name) for name in names)):
            if not isinstance(unit, Unit):
                continue
            changes = {"local_binder": key}
            if unit.sense() == "pronoun" and (unit is anchor or all(unit is not member for member in units)):
                if unit is not anchor and deixis.resolve(
                    [referent], deixis.Origo(reading.sentence_index, unit.span),
                    dimension="variable", journal=journal, source=match.rule.id,
                ) is None:
                    continue
                changes["obligations"] = [
                    Obligation(ob.role, ob.need, PATTERN, ob.optional)
                    if ob.need == "refers" else ob for ob in unit.obligations()
                ]
            reading.record("pattern-variable", unit, changes,
                           f"bound to local {binder} in {match.rule.id}", rule_id=match.rule.id)
    references = construction_references(result.match.rule, result.match.slots)
    if references:
        projected = project_references(references, result.match.slots, reg, sentence_index=reading.sentence_index)
        if projected is None:
            return
        for slot, unit in result.match.slots.items():
            replacement = projected.get(slot)
            if not isinstance(unit, Unit) or replacement is unit:
                continue
            changes = {key: value for key, value in replacement.features.items()
                       if value != unit.features.get(key)}
            if changes:
                reading.record(
                    "pattern-reference", unit, changes,
                    f"reference bound by complete construction {result.match.rule.id}",
                    rule_id=result.match.rule.id,
                )
    for slot_name, needs in getattr(result.match.rule, "bindings", {}).items():
        unit = result.match.slots.get(slot_name)
        if not isinstance(unit, Unit):
            continue
        # An omitted optional antecedent supplies no role. Leave the
        # original obligation intact for ordinary resolution or diagnosis.
        needs = {role: slot for role, slot in needs.items() if slot in result.match.slots}
        if not needs:
            continue
        updated = [Obligation(ob.role, ob.need,
                   target=result.match.slots[needs[ob.need]], optional=ob.optional)
                   if ob.need in needs else ob for ob in unit.obligations()]
        reading.record("pattern-bind", unit, {"obligations": updated},
                       f"unit roles bound by complete construction {result.match.rule.id}",
                       rule_id=result.match.rule.id)
    for slot_name, needs in result.match.rule.satisfies.items():
        unit = result.match.slots.get(slot_name)
        if not isinstance(unit, Unit):
            continue  # compile validation rejects spans; fail closed at runtime
        obligations = unit.obligations()
        updated = list(obligations)
        changed = False
        for index, obligation in enumerate(obligations):
            if obligation.need not in needs or obligation.met:
                continue
            updated[index] = Obligation(
                obligation.role,
                obligation.need,
                target=PATTERN,
                optional=obligation.optional,
            )
            changed = True
        if changed:
            reading.record(
                "pattern-satisfy",
                unit,
                {"obligations": updated},
                f"{unit.surface!r} obligations satisfied structurally by "
                f"rule {result.match.rule.id}",
                rule_id=result.match.rule.id,
            )
    if result.match.sub_sense_narrowings:
        units_by_uid = {unit.uid: unit for unit in reading.units}
        for uid, subs in result.match.sub_sense_narrowings.items():
            unit = units_by_uid.get(uid)
            if unit is None:
                continue
            current = unit.sub_senses()
            ordered = [s for s in current if s in subs]
            if not ordered or len(ordered) >= len(current):
                continue
            changes: dict = {"sub_senses": ordered}
            if len(ordered) == 1:
                changes["sub_sense"] = ordered[0]
            reading.record(
                "select-sub-sense",
                unit,
                changes,
                f"construction {result.match.rule.id} narrows {unit.surface!r} sub-sense",
                rule_id=result.match.rule.id,
            )


def collect_gaps(readings: list[Reading]) -> list[Gap]:
    gaps: list[Gap] = []
    for reading in readings:
        for unit in reading.units:
            if unit.features.get("unknown"):
                gaps.append(Gap(reading.sentence_index, "unknown-word", (unit.surface,)))
            if unit.features.get("ambiguous"):
                gaps.append(Gap(reading.sentence_index, "ambiguous-sense", (unit.surface,)))
            for ob in unit.unmet():
                gaps.append(
                    Gap(reading.sentence_index, "unmet-obligation", (unit.surface, ob.need))
                )
    return gaps


def _discourse_candidates(
    readings: list[Reading], upto: int, reg: Registry | None, pronoun: Unit | None = None,
) -> dict[ReferenceIdentity, tuple[int, Unit]]:
    """Names and competing participants before `upto`, keyed by full identity.

    Carries each candidate's sentence index alongside the unit: a Unit knows its span
    but not which sentence it is in, and the PERSON axis needs both to be locatable.
    """
    out: dict[ReferenceIdentity, tuple[int, Unit]] = {}
    for reading in readings:
        if reading.sentence_index >= upto:
            continue
        subjects = {id(ob.target) for verb in reading.units if verb.sense() == "verb"
                    for ob in verb.obligations() if ob.need == "subject" and ob.met}
        if reg is not None and pronoun is not None and personal_form(pronoun, reg):
            _collect_person_mentions(out, reading, reg, pronoun)
        for index, unit in enumerate(reading.units):
            if unit.features.get("local_binder") or unit.features.get("class_location"):
                continue
            if unit.sense() == "name" or unit.features.get("discourse_participant"):
                out[reference_from_unit(unit)] = (reading.sentence_index, unit)
            # A prior subject personal pronoun that already resolved to a named
            # participant (e.g. "Silvia's bakery ... She orders ...") keeps that
            # participant active for later possessive references ("her order").
            if (unit.sense() == "pronoun" and id(unit) in subjects
                    and reg is not None and personal_form(unit, reg)):
                target = next(
                    (ob.target for ob in unit.obligations()
                     if ob.need == "refers" and ob.met and isinstance(ob.target, Unit)),
                    None,
                )
                if target is not None and target.sense() == "name":
                    out[reference_from_unit(target)] = (reading.sentence_index, target)
            # An owned plural subject, or its preceding indexed collection, preserves
            # its explicit named owner: condensation must not erase that
            # discourse participant. Keep all competing names in the pool.
            owner = unit.features.get("owner_antecedent")
            if (reg is not None and isinstance(owner, Unit) and owner.sense() == "name"
                    and ((id(unit) in subjects and unit.features.get("number") == "plural")
                         or (unit.features.get("label")
                             and reg.word_in_category(unit.features.get("lemma", ""), "numeric_index_head")
                             and index + 1 < len(reading.units)
                             and id(reading.units[index + 1]) in subjects
                             and reading.units[index + 1].features.get("number") == "plural"))):
                out[reference_from_unit(owner)] = (reading.sentence_index, owner)
    return out


def _only_geographic_location_mentions(identity, readings, upto, reg):
    """Semantic location typing requires a locative use at every mention.

    Declared `geographic_area` names qualify under any `spatial_location_preposition`.
    Unregistered capitalized proper names ("Rome" in "works in Rome") qualify
    under the narrower interior locative `quantity_location_preposition` ("in",
    "inside", "within") when they never appear as a clause subject.
    """
    is_declared_geo = reg.word_in_category(identity.head, "geographic_area")
    mentions = [
        (r, u)
        for r in readings
        if r.sentence_index < upto
        for u in r.units
        if u.sense() == "name" and reference_from_unit(u) == identity
    ]
    if not mentions:
        return False
    if is_declared_geo:
        prep_cat = "spatial_location_preposition"
    elif identity.head not in reg.lexicon:
        prep_cat = "quantity_location_preposition"
    else:
        return False
    return all(
        any(
            reg.word_in_category(
                p.features.get("lemma", ""), prep_cat
            )
            and any(ob.need == "object" and ob.target is u for ob in p.obligations())
            for p in r.units
        )
        and not any(
            v.sense() == "verb"
            and any(ob.need == "subject" and ob.target is u for ob in v.obligations())
            for v in r.units
        )
        for r, u in mentions
    )


def _only_prenominal_modifier_mentions(identity, readings, upto, reg):
    """An unregistered capitalized token used strictly as a prenominal modifier
    inside an article-determined noun phrase ('a huge Christmas party',
    'a new Toyota van') modifies its head noun rather than introducing a
    personal discourse participant."""
    if identity.head in reg.lexicon:
        return False
    mentions = [
        (r, idx, u)
        for r in readings
        if r.sentence_index < upto
        for idx, u in enumerate(r.units)
        if u.sense() == "name" and reference_from_unit(u) == identity
    ]
    if not mentions:
        return False
    for r, idx, u in mentions:
        if idx == 0 or idx + 1 >= len(r.units):
            return False
        if r.units[idx + 1].sense() != "noun":
            return False
        cursor = idx - 1
        while cursor >= 0 and r.units[cursor].sense() == "adjective":
            cursor -= 1
        if cursor < 0 or r.units[cursor].sense() != "article":
            return False
        if any(
            v.sense() == "verb"
            and any(ob.need == "subject" and ob.target is u for ob in v.obligations())
            for v in r.units
        ):
            return False
    return True


def _intra_sentence_clause_candidates(
    reading: Reading, pronoun: Unit, reg: Registry | None, *, prior=(),
) -> dict[ReferenceIdentity, tuple[int, Unit]]:
    """Participants in an earlier coordinated/subordinated clause of
    the same sentence ("Tom bought 10 apples, but he lost 3 apples",
    "Tom lost 3 apples, so he bought 5 more apples",
    "Mary said that she has 6 apples").

    Requires both a clause-separating conjunction or complementizer strictly
    before `pronoun` and a finite verb strictly before that boundary, so
    same-clause coordinations ("Tom and he") and same-clause objects
    ("Tom saw him") never enter the candidate pool. Restricted to animate
    pronouns so dummy/inanimate "it" never resolves to a person name.
    Still arbitrated by strict uniqueness via `deixis.resolve`.
    """
    if reg is not None:
        fold = pronoun.features.get("lemma", pronoun.features.get("fold", ""))
        if not any(
            reg.word_in_category(fold, cat)
            for cat in (
                "animate_pronoun",
                "animate_object_pronoun",
                "third_person_animate_possessive_determiner",
                "standalone_possessive_pronoun",
            )
        ):
            return {}
    units = reading.units
    try:
        p_idx = units.index(pronoun)
    except ValueError:
        return {}
    conj_idx = None
    for i in range(p_idx - 1, -1, -1):
        if units[i].sense() in ("conjunction", "complementizer"):
            conj_idx = i
            break
        if units[i].sense() == "verb":
            # Pronoun is an object/complement after its own clause's verb;
            # keep looking back in case a conjunction preceded that verb.
            continue
    if conj_idx is None or conj_idx == 0:
        # Fronted concessive clause ("Although Tom wanted 10 apples, he bought 4"):
        # a sentence-initial concessive conjunction plus a finite verb followed
        # by a comma separates the subordinate clause from the main clause.
        if (
            reg is not None
            and units
            and units[0].sense() == "conjunction"
            and reg.word_in_category(
                units[0].features.get("lemma", units[0].features.get("fold", "")),
                "concessive_conjunction",
            )
        ):
            conj_idx = None
            for i in range(p_idx - 1, 0, -1):
                if units[i].surface == "," and any(u.sense() == "verb" for u in units[1:i]):
                    conj_idx = i
                    break
        if conj_idx is None or conj_idx == 0:
            return {}
    # Require a verb strictly before the clause boundary (confirming an earlier
    # full clause, not a coordinated NP like "Tom and he").
    if not any(u.sense() == "verb" for u in units[:conj_idx]):
        return {}
    out: dict[ReferenceIdentity, tuple[int, Unit]] = {}
    if reg is not None and personal_form(pronoun, reg):
        _collect_person_mentions(out, reading, reg, pronoun, before=conj_idx, prior=prior)
    for u in units[:conj_idx]:
        if u.features.get("local_binder") or u.features.get("class_location"):
            continue
        if u.sense() == "name" or u.features.get("discourse_participant"):
            out[reference_from_unit(u)] = (reading.sentence_index, u)
    return out


_ORIGO_UNITS: dict[str, Unit] = {
    "speaker": Unit(
        -101,
        (Word("i", -1),),
        {"senses": ["name"], "fold": "i", "lemma": "i", "origo_role": "speaker"},
    ),
    "speaker_group": Unit(
        -102,
        (Word("we", -1),),
        {"senses": ["name"], "fold": "we", "lemma": "we", "origo_role": "speaker_group", "number": "plural"},
    ),
    "addressee": Unit(
        -103,
        (Word("you", -1),),
        {"senses": ["name"], "fold": "you", "lemma": "you", "origo_role": "addressee"},
    ),
}


def _origo_role_for_pronoun(unit: Unit, reg: Registry | None) -> str | None:
    """Return the Bühler PERSON origo role for direct 1st/2nd-person pronouns."""
    if reg is None or unit.sense() != "pronoun":
        return None
    fold = unit.features.get("fold", "")
    if reg.word_in_category(fold, "first_person_singular_pronoun"):
        return "speaker"
    if reg.word_in_category(fold, "first_person_plural_pronoun") or reg.word_in_category(
        fold, "first_person_plural_object_pronoun"
    ):
        return "speaker_group"
    if reg.word_in_category(fold, "second_person_pronoun"):
        return "addressee"
    return None


def origo_roles_in_text(text: str | None, reg: Registry) -> frozenset[str] | None:
    """Return the direct 1st/2nd-person origo roles appearing in `text`, or None."""
    if text is None:
        return None
    from .tokenize import tokenize
    roles: set[str] = set()
    for unit in tokenize(text).units:
        fold = unit.surface.casefold()
        if reg.word_in_category(fold, "first_person_singular_pronoun"):
            roles.add("speaker")
        elif reg.word_in_category(fold, "first_person_plural_pronoun") or reg.word_in_category(
            fold, "first_person_plural_object_pronoun"
        ):
            roles.add("speaker_group")
        elif reg.word_in_category(fold, "second_person_pronoun"):
            roles.add("addressee")
    return frozenset(roles)


def _in_reported_or_quoted_speech(reading: Reading, unit: Unit, reg: Registry | None) -> bool:
    """Suppress direct 1st/2nd-person origo binding inside quoted speech or
    clausal-attitude complements where speaker perspective can shift."""
    if any(ch in reading.text for ch in ('"', "\u201c", "\u201d")):
        return True
    if reg is None:
        return False
    try:
        idx = reading.units.index(unit)
    except ValueError:
        return False
    comp_idx = None
    for i in range(idx - 1, -1, -1):
        if reading.units[i].sense() == "complementizer":
            comp_idx = i
            break
    if comp_idx is None:
        return False
    return any(
        u.sense() == "verb"
        and reg.word_in_category(u.features.get("fold", ""), "clausal_attitude_verb")
        for u in reading.units[:comp_idx]
    )


def _intra_sentence_plural_clause_candidates(
    reading: Reading, pronoun: Unit, reg: Registry | None
) -> dict[ReferenceIdentity, tuple[int, Unit]]:
    """Plural inanimate/counted NP antecedent in an earlier clause of the
    same sentence across a causal subordinator ("Tom threw away 3 apples
    because they were rotten")."""
    if reg is None:
        return {}
    units = reading.units
    try:
        p_idx = units.index(pronoun)
    except ValueError:
        return {}
    conj_idx = None
    for i in range(p_idx - 1, -1, -1):
        u = units[i]
        if u.sense() == "conjunction" and reg.word_in_category(
            u.features.get("lemma", u.features.get("fold", "")),
            "causal_conjunction",
        ):
            conj_idx = i
            break
    if conj_idx is None or not any(u.sense() == "verb" for u in units[:conj_idx]):
        return {}
    out: dict[ReferenceIdentity, tuple[int, Unit]] = {}
    for u in units[:conj_idx]:
        if u.sense() != "noun":
            continue
        is_plural = u.features.get("number") == "plural" or (
            u.features.get("value_kind") == "count" and u.features.get("value") != 1
        )
        if is_plural:
            out[reference_from_unit(u)] = (reading.sentence_index, u)
    return out


def _named_possessor_candidates(
    readings: list[Reading], upto: int
) -> dict[ReferenceIdentity, tuple[int, Unit]]:
    """Named possessors of prior subjects, when ordinary antecedents are absent.

    An owned inanimate subject may hide the only person mention during
    condensation. Recover the real source unit, never an invented person or
    gender. Owners buried in objects or relational complements do not establish
    this foreground subject context. Existing antecedent paths take precedence.
    """
    out: dict[ReferenceIdentity, tuple[int, Unit]] = {}
    foreground_owner = False
    for reading in readings:
        if reading.sentence_index >= upto:
            continue
        subjects = {id(ob.target) for verb in reading.units if verb.sense() == "verb"
                    for ob in verb.obligations() if ob.need == "subject" and ob.met}
        for unit in reading.units:
            owner = unit.features.get("owner_antecedent")
            if isinstance(owner, Unit) and owner.sense() == "name":
                out[reference_from_unit(owner)] = (reading.sentence_index, owner)
                foreground_owner |= id(unit) in subjects
    # Foreground ownership licenses the fallback, but never erases another
    # explicit owner (including a coordinated subject that the binder left
    # unattached). Such a rival keeps the reference ambiguous.
    return out if foreground_owner else {}


def _possible_person(unit, reg):
    return any(reg.unit_in_category(unit, category)
               for category in ("person", "animate", "potential_person_role"))


def _binding_block(identity, target, reg):
    if target.sense() != "noun":
        return None
    if isinstance(identity, ReferenceIdentity) and identity.utterance_anchor is not None:
        # A fresh introduction may compete but its facts do not carry the
        # occurrence key. Never bind it back to the first person's facts.
        return "repeated-introduction"
    if not personal_antecedent(target, reg):
        return "unlicensed-person-role"
    return None


def _participant_arguments(units, reg):
    """Recover coordinated subjects when only the final head carries the link."""
    participants = set()
    owned = {u.features["owner_ref_uid"]: u for u in units if "owner_ref_uid" in u.features}
    for verb in units:
        if verb.sense() != "verb":
            continue
        for ob in verb.obligations():
            if not isinstance(ob.target, Unit) or ob.target not in units:
                continue
            if ob.need == "dobj" and not reg.unit_in_category(verb, "copula"):
                # The nearest nominal can be the possessive determiner.
                # The object participant is its explicitly attached head.
                participants.add(owned.get(ob.target.uid, ob.target))
            if ob.need != "subject":
                continue
            participants.add(ob.target)
            index = units.index(ob.target)
            while index:
                head = units[index]
                if units[index - 1].sense() == "article" or head.features.get("owner_ref_uid") == units[index - 1].uid:
                    index -= 1
                if index < 2 or not reg.unit_in_category(units[index - 1], "holder_list_conjunction"):
                    break
                index -= 2
                if units[index].sense() not in {"name", "noun"}:
                    break
                participants.add(units[index])
    return participants


def _collect_person_mentions(out, reading, reg, pronoun, *, before=None, prior=()):
    """Discover possible individuals independently of permission to bind.

    A subject or core object introduces a participant. A predicative role
    describes its subject. A dependent role inside a prepositional phrase
    or distribution list does not by itself establish an independent actor.
    A matched construction can still mark an explicit discourse participant.
    """
    form = getattr(reg.lexicon.get(pronoun.surface.casefold()), "anaphoric_form", None)
    units = reading.units[:before]
    participants = _participant_arguments(units, reg)
    # Explicitly established participants can also occur outside the
    # subject/object links, e.g. a comparison standard in a transfer.
    # An unlicensed prepositional phrase alone still introduces no actor.
    participants.update(u for u in units if u.features.get("event_roles"))
    if any(u.sense() == "preposition" and reg.unit_in_category(u, "recipient_receipt_preposition")
           for u in units):
        participants.update(link.dependent for link in participant_links(reading, reg)
                            if link.role == "recipient" and link.predicate in units)
    for index, unit in enumerate(units):
        if (unit.sense() != "noun" or unit not in participants or unit.features.get("observation_actor")
                or unit.features.get("local_binder") or unit.features.get("class_location")
                or (form and unit.features.get("number") not in form.referent_numbers)):
            continue
        if index and units[index - 1].sense() == "quantifier":
            continue
        if not _possible_person(unit, reg):
            continue
        if not is_referential_entity(reading, unit, reg, bare_reference_category="animate"):
            continue
        identity = reference_from_unit(unit)
        # Occurrence keys belong only to this candidate pool. They neither
        # change the nominal facts nor prove distinctness for joint roles.
        if ((identity in out or identity in prior) and index
                and reg.unit_in_category(units[index - 1], "indefinite_article")):
            identity = replace(identity, utterance_anchor=(reading.sentence_index, unit.uid))
        out[identity] = (reading.sentence_index, unit)


def _stated_subject_candidates(readings, reading, reg, pronoun):
    """Match the whole predicate before seeking a nominal in asserted discourse.

    Keep separate mentions separate, even for repeated introductions of the
    same class. The ordinary discourse resolver decides ties. Admission still
    requires a complete re-read with all agreement and binding checks.
    """
    from .patterns import _slot_ok, _try_match_at

    if (reading.assumption or reading.question_host or not reading.sentence_index
            or reading.units[0] is not pronoun
            or not reg.unit_in_category(pronoun, "nonpersonal_subject_pronoun")):
        return None
    slots = [tokens[0] for rule in reg.subject_premises if (tokens := rule.match["sentence"])
             and _try_match_at(reading.units, 1, tokens[1:], reg, {}, []) == len(reading.units)]
    if not slots:
        return None
    candidates = {}
    for prior in readings:
        if prior.assumption or prior.sentence_index >= reading.sentence_index:
            continue
        for verb in prior.units:
            if verb.sense() != "verb":
                continue
            for link in verb.obligations():
                noun = link.target
                if (link.need in ("subject", "dobj") and isinstance(noun, Unit)
                        and noun.sense() == "noun" and is_referential_entity(prior, noun, reg)
                        and any(_slot_ok(noun, token, reg) for token in slots)
                        and reference_from_unit(noun).resolved):
                    candidates[prior.sentence_index, noun.uid] = (prior.sentence_index, noun)
    return candidates


def _measured_object_candidates(readings, reading, reg, pronoun):
    """Continue one explicitly measured object in a measurement or valuation frame.

    Named owners are not substituted for their assets. Competing physical
    referents and repeated indefinite introductions keep the reference unresolved.
    """
    if not reg.word_in_category(pronoun.features.get('lemma', ''), 'measured_object_reference_form'):
        return None
    stated = _stated_subject_candidates(readings, reading, reg, pronoun)
    if stated is not None:
        return stated
    valuation = any(reg.word_in_category(u.features.get('lemma', ''), 'valuation_descriptor')
                    for u in reading.units)
    if not (valuation or any(reg.word_in_category(u.features.get('lemma', ''), 'mass_dimension_noun')
                for u in reading.units)
            and any(reg.word_in_category(u.features.get('lemma', ''), cat)
                    for u in reading.units
                    for cat in ('measurement_change_verb', 'measurement_mass_verb', 'valuation_descriptor'))):
        return None
    from .reference_identity import constrains
    prior = [r for r in readings if r.sentence_index < reading.sentence_index]
    measured = {}
    mentions = []
    for source in prior:
        for index, unit in enumerate(source.units):
            if unit.sense() != 'noun' or not reg.word_in_category(
                    unit.features.get('lemma', ''), 'measured_object_reference_target'):
                continue
            ref = reference_from_unit(unit)
            if not ref.resolved:
                return {}
            indefinite = index > 0 and reg.word_in_category(
                source.units[index - 1].features.get('lemma', ''), 'indefinite_article')
            mentions.append((ref, indefinite))
            if any(predicate.sense() == 'verb'
                   and reg.word_in_category(predicate.features.get('lemma', ''), 'measurement_mass_verb')
                   and any(ob.need == 'subject' and ob.target is unit for ob in predicate.obligations())
                   and any(amount.features.get('value_kind') == 'count'
                           and reg.word_in_category(amount.features.get('lemma', ''), 'mass_unit')
                           for amount in source.units)
                   for predicate in source.units):
                measured[ref] = (source.sentence_index, unit)
    if not measured:
        return None
    if len(measured) != 1:
        return {}
    ref = next(iter(measured))
    seen = False
    for mention, indefinite in mentions:
        if not constrains(mention, ref) or seen and indefinite:
            return {}
        seen = True
    return measured


def _measured_actor_candidates(readings, reading, reg, pronoun):
    """Continue one explicit measurement subject with a possible living role without assigning a
    globally personal sense to an ambiguous noun or an animal.

    This fallback requires a measurement predicate in the continuation and
    one prior measured subject. Any competing possible living mention or repeated
    indefinite introduction keeps the reference unresolved.
    """
    predicates = [u for u in reading.units if "verb" in u.senses()]
    state = any(reg.word_in_category(u.features.get("lemma", ""), "measurement_mass_verb")
                and any(ob.need == "subject" and ob.target is pronoun for ob in u.obligations())
                for u in predicates)
    change = (any(reg.word_in_category(u.features.get("lemma", ""), "measurement_change_verb")
                  for u in predicates)
              and any(u.features.get("value_kind") == "count"
                      and reg.word_in_category(u.features.get("lemma", ""), "mass_unit")
                      for u in reading.units))
    owned_measurement = (
        reg.word_in_category(pronoun.features.get("lemma", ""), "third_person_animate_possessive_determiner")
        and any(
            u.features.get("owner_ref_uid") == pronoun.uid
            and reg.word_in_category(u.features.get("lemma", ""), "mass_dimension_noun")
            for u in reading.units
        )
    )
    if reg.word_in_category(pronoun.features.get("lemma", ""), "possessive_determiner"):
        if not owned_measurement:
            return {}
    elif not (state or change):
        return {}
    mentions, measured = {}, set()
    for prior in readings:
        if prior.sentence_index >= reading.sentence_index:
            continue
        for index, unit in enumerate(prior.units):
            if unit.sense() != "noun" or not any(reg.word_in_category(
                    unit.features.get("lemma", ""), category)
                    for category in ("living_agent", "potential_person_role")):
                continue
            identity = reference_from_unit(unit)
            if not identity.resolved:
                return {}
            if identity in mentions and not (index > 0 and reg.word_in_category(
                    prior.units[index - 1].features.get("lemma", ""), "definite_article")):
                return {}
            mentions[identity] = (prior.sentence_index, unit)
            if any(verb.sense() == "verb"
                   and reg.word_in_category(verb.features.get("lemma", ""), "measurement_mass_verb")
                   and any(ob.need == "subject" and ob.target is unit for ob in verb.obligations())
                   and any(amount.features.get("value_kind") == "count"
                           and reg.word_in_category(amount.features.get("lemma", ""), "mass_unit")
                           for amount in prior.units)
                   for verb in prior.units):
                measured.add(identity)
    return mentions if len(mentions) == 1 and set(mentions) == measured else {}


def _prior_location_anaphor_candidates(
    readings: list[Reading], reading: Reading, unit: Unit, reg: Registry
) -> dict[tuple[int, int], tuple[int, Unit]] | None:
    """Prior locations for a locative pronoun or a selected container object.

    ``None`` means the pronoun is not in this grammatical position; an empty
    dictionary means that it is, but no compatible antecedent exists. Keeping
    those cases distinct prevents a location ``it`` from falling through to
    the ordinary proper-name candidate pool.
    """

    lemma = unit.features.get("lemma", unit.features.get("fold", ""))
    if not reg.word_in_category(lemma, "singular_location_anaphor"):
        return None
    governed = any(
        predicate.sense() == "preposition"
        and reg.word_in_category(
            predicate.features.get(
                "lemma", predicate.features.get("fold", "")
            ),
            "quantity_location_preposition",
        )
        and any(
            obligation.need == "object"
            and obligation.met
            and obligation.target is unit
            for obligation in predicate.obligations()
        )
        for predicate in reading.units
    )
    container_object = any(
        predicate.sense() == "verb"
        and reg.word_in_category(predicate.features.get("lemma", ""), "container_filling_verb")
        and any(ob.need == "dobj" and ob.target is unit for ob in predicate.obligations())
        for predicate in reading.units
    )
    if not (governed or container_object):
        return None
    target_category = "volumetric_container" if container_object else "quantity_location"
    return {
        (candidate_reading.sentence_index, candidate.uid): (
            candidate_reading.sentence_index,
            candidate,
        )
        for candidate_reading in readings
        if candidate_reading.sentence_index < reading.sentence_index
        for candidate in candidate_reading.units
        if candidate.sense() == "noun"
        and reg.word_in_category(
            candidate.features.get(
                "lemma", candidate.features.get("fold", "")
            ),
            target_category,
        )
    }


def _indexed_continuation_candidates(readings, reading, unit, reg):
    """A consecutive indexed observation can continue one named prefix actor.

    This is a bounded quantitative construction, not a recency preference:
    the immediately preceding sentence must state one initial-period average,
    and the current observation must be its very next period in the same unit.
    """
    if (
        reg is None
        or unit.features.get("number") != "singular"
        or not reg.word_in_category(
            unit.features.get("fold", ""), "clause_subject_personal_pronoun"
        )
        or not any(
            v.sense() == "verb"
            and reg.word_in_category(
                v.features.get("lemma", ""), "indexed_progress_predicate"
            )
            and any(
                ob.need == "subject" and ob.target is unit for ob in v.obligations()
            )
            for v in reading.units
        )
    ):
        return None
    indexed = []
    for period in reading.units:
        if not reg.word_in_category(
            period.features.get("lemma", ""), "duration_measure"
        ):
            continue
        label = period.features.get("label")
        ordinal = reg.attrs.get(period.features.get("qualifier", ""), {}).get(
            "ordinal_index"
        )
        if label is not None:
            try:
                ordinal = float(label)
            except ValueError:
                continue
        if ordinal is not None:
            indexed.append((period.features["lemma"], ordinal))
    if len(indexed) != 1:
        return None
    prior = next(
        (r for r in readings if r.sentence_index == reading.sentence_index - 1), None
    )
    if prior is None:
        return {}
    prefixes = [
        p
        for p in prior.units
        if p.features.get("lemma") == indexed[0][0]
        and p.features.get("value_kind") == "count"
        and reg.word_in_category(
            p.features.get("qualifier", ""), "initial_sequence_ordinal"
        )
    ]
    if len(prefixes) != 1 or prefixes[0].features["value"] + 1 != indexed[0][1]:
        return {}
    subjects = {
        reference_from_unit(ob.target): (prior.sentence_index, ob.target)
        for verb in prior.units
        if verb.sense() == "verb"
        and verb.features.get("pattern_consumed")
        and reg.word_in_category(verb.features.get("lemma", ""), "averaging_verb")
        for ob in verb.obligations()
        if ob.need == "subject"
        and isinstance(ob.target, Unit)
        and ob.target.sense() == "name"
    }
    names = {reference_from_unit(u) for u in prior.units if u.sense() == "name"}
    return subjects if len(subjects) == 1 and names == set(subjects) else {}


def _prior_nonpersonal_actor_candidates(readings, reading, unit, reg):
    """An opted-in impersonal subject continues one explicit resource actor.

    Objects, source attributions and personal names cannot nominate an actor.
    Definite repeats retain one identity; competing identities and repeated
    indefinite introductions remain ambiguous rather than winning by recency.
    """
    if (not reg.word_in_category(unit.features.get("lemma", ""), "measured_object_reference_form")
            or not (any(
                predicate.sense() == "verb"
                and any(reg.word_in_category(predicate.features.get("lemma", ""), category)
                        for category in ("resource_usage_verb", "retention_verb", "allocation_transfer_verb",
                                         "nonpersonal_actor_predicate", "inventory_production_action"))
                and any(ob.need == "subject" and ob.target is unit for ob in predicate.obligations())
                for predicate in reading.units)
                or reg.word_in_category(unit.features.get('lemma', ''), 'possessive_determiner')
                and any(owned.features.get('owner_ref_uid') == unit.uid
                        and reg.word_in_category(owned.features.get('lemma', ''), 'quantitative_property_noun')
                        for owned in reading.units))):
        return None
    candidates = {}
    seen = set()
    for prior in readings:
        if prior.sentence_index >= reading.sentence_index:
            continue
        for predicate in prior.units:
            if predicate.sense() != "verb":
                continue
            if reg.word_in_category(predicate.features.get('fold', ''), 'source_attribution_predicate'):
                continue
            for obligation in predicate.obligations():
                target = obligation.target
                if (obligation.need == "subject" and isinstance(target, Unit)
                        and target.sense() == "noun"
                        and reg.word_in_category(target.features.get("lemma", ""), "nonpersonal_resource_actor")):
                    mention = (prior.sentence_index, target.uid)
                    if mention in seen:
                        continue
                    seen.add(mention)
                    identity = reference_from_unit(target)
                    if identity in candidates:
                        index = prior.units.index(target)
                        definite = index > 0 and reg.word_in_category(
                            prior.units[index - 1].features.get('lemma', ''), 'definite_article')
                        if not definite and not target.features.get('owner_resolved'):
                            return {}
                    candidates[identity] = (prior.sentence_index, target)
    return candidates if len(candidates) == 1 else {}


def _emphatic_owner(reading, determiner, reg):
    index = reading.units.index(determiner) + 1
    return (index < len(reading.units) and reading.units[index].sense() == "adjective"
            and reg.unit_in_category(reading.units[index], "possessive_emphatic_adjective"))


def _local_possessive_subject_candidates(
    reading: Reading, determiner: Unit, reg: Registry, *, readings=(), discourse=None,
) -> dict[ReferenceIdentity, tuple[int, Unit]]:
    """The unique preceding subject available to a possessive determiner.

    A governed determiner has a strong clause-local reading in forms such as
    ``Maya has ... her sister`` and ``the teacher is ... her child``.  This
    path is deliberately narrower than general pronoun binding: the unit must
    actually govern an owned noun, the subject must already be obligation-
    bound, and exactly one distinct subject may precede the determiner.
    Objects and unrelated nearby animate nouns never enter the candidate set.
    """

    determiner_lemma = determiner.features.get(
        "lemma", determiner.features.get("fold", "")
    )
    emphatic_own = _emphatic_owner(reading, determiner, reg)
    if not reg.word_in_category(
        determiner_lemma, "clause_subject_possessive_determiner"
    ) or not (
        emphatic_own
        or any(
            unit.features.get("owner_ref_uid") == determiner.uid
            for unit in reading.units
        )
    ):
        return {}
    ordinary_owner = (bool(discourse) and not emphatic_own
                      and reg.unit_in_category(determiner, "third_person_animate_possessive_determiner"))
    candidates: dict[ReferenceIdentity, tuple[int, Unit]] = {}
    for predicate in reading.units:
        if predicate.sense() != "verb":
            continue
        for obligation in predicate.obligations():
            subject = obligation.target
            if (
                obligation.need != "subject"
                or not obligation.met
                or not isinstance(subject, Unit)
                or subject.span[0] >= determiner.span[0]
            ):
                continue
            if (subject.features.get("liability_reference") and
                    reg.unit_in_category(determiner, "third_person_animate_possessive_determiner")):
                # A debt can never be the animate owner of a deadline.
                continue
            target = subject
            seen: set[int] = set()
            while target.sense() == "pronoun" and id(target) not in seen:
                seen.add(id(target))
                referent = next(
                    (
                        item.target
                        for item in target.obligations()
                        if item.need == "refers"
                        and item.met
                        and isinstance(item.target, Unit)
                    ),
                    None,
                )
                if referent is None:
                    break
                target = referent
            # Third-person clause-subject possessives (his/her/its/their)
            # cannot co-refer with a 1st/2nd-person direct utterance origo
            # (I/we/you).
            if target.features.get("origo_role") is not None:
                continue
            # Local binding must respect the same pack-owned person eligibility
            # as ordinary singular personal reference. A local common noun is
            # not automatically a person; nonpersonal possessives are separate.
            if (target.sense() == "noun"
                    and reg.word_in_category(determiner_lemma, "third_person_animate_possessive_determiner")
                    and not _possible_person(target, reg)):
                continue
            # A pending subject supplies a pool for joint resolution. Keep
            # that local evidence ahead of a previous owner of the same noun.
            # Once a name is established, an incompatible form leaves the
            # determiner free to draw on its own visible antecedents.
            if ordinary_owner and target.sense() == "name" and not compatible_mentions(
                    target, [determiner.surface], reg, visible_person_readings(readings, reading),
                    personal=True):
                continue
            candidates[reference_from_unit(target)] = (reading.sentence_index, target)
    return candidates if len(candidates) == 1 else {}


def _prior_possessive_owner_candidates(
    readings: list[Reading], reading: Reading, determiner: Unit, reg: Registry,
    local_owners=(),
) -> dict[ReferenceIdentity, tuple[int, Unit]] | None:
    """Continue the nearest already-resolved owner of the same noun head."""

    owned_heads = {
        unit.features.get("lemma", unit.features.get("fold", ""))
        for unit in reading.units
        if unit.features.get("owner_ref_uid") == determiner.uid
    }
    if len(owned_heads) != 1:
        return {}
    head = next(iter(owned_heads))
    prior_owned: Unit | None = None
    prior_reading: Reading | None = None
    for candidate_reading in reversed(readings):
        if candidate_reading.sentence_index >= reading.sentence_index:
            continue
        for candidate in candidate_reading.units:
            if (
                candidate.sense() == "noun"
                and candidate.features.get(
                    "lemma", candidate.features.get("fold", "")
                )
                == head
            ):
                prior_owned = candidate
                prior_reading = candidate_reading
                break
        if prior_owned is not None:
            break
    if prior_owned is None or prior_reading is None:
        return {}
    if not prior_owned.features.get("owner_resolved"):
        # An explicit owner awaiting the next fixpoint round cannot be
        # silently replaced by a discourse name on a repeated noun.
        if "owner_ref_uid" in prior_owned.features and not local_owners:
            return None
        return {}
    owner = reference_from_unit(prior_owned).owner
    if owner is None or not owner.resolved:
        return {}
    # An explicit earlier possessive supplies form evidence independently of
    # the owner's name. A conflicting paradigm cannot fall back to that name.
    from .reference_bindings import anaphoric_forms_agree, referent_number
    prior_determiner = next((u for u in prior_reading.units
                             if u.uid == prior_owned.features.get("owner_ref_uid")), None)
    number = referent_number(prior_determiner) if prior_determiner is not None else None
    if (prior_determiner is not None and prior_determiner.sense() == "pronoun"
            # Anonymous anchored owners retain their existing independent
            # identity contract; no nominal number is inferred for them.
            and number is not None
            and getattr(reg.lexicon.get(prior_determiner.surface.casefold()), "anaphoric_form", None)
            and getattr(reg.lexicon.get(determiner.surface.casefold()), "anaphoric_form", None)
            and not anaphoric_forms_agree(
                [prior_determiner.surface, determiner.surface],
                number, reg)):
        return {} if any(local != owner for local in local_owners) else None
    targets = [
        (candidate_reading.sentence_index, unit)
        for candidate_reading in readings
        if candidate_reading.sentence_index < reading.sentence_index
        for unit in candidate_reading.units
        if reference_from_unit(unit) == owner
    ]
    if not targets:
        return {}
    target_sentence, target = max(
        targets, key=lambda item: (item[0], item[1].span)
    )
    return {owner: (target_sentence, target)}


def subject_group(
    readings: list[Reading],
    upto: int,
    reg: Registry,
    group_entities: frozenset[str] = frozenset(),
    relation_sentences: frozenset[int] = frozenset(),
    member_source: int | None = None,
) -> tuple[tuple[str, ...], tuple[Unit, ...]] | None:
    """One conservative plural referent made from prior entity subjects.

    A member needs semantic participation in a committed entity-bearing fact.
    Thus ``Mary has twice as many as Tom ... they`` includes Tom, while the
    incidental object in ``Mary sees Zoe`` does not. A name left outside the
    fact set makes the group ambiguous, except inside a sentence whose
    committed quantitative Relation may itself have collapsed a coordinated
    standard (``Dilan and Ashley combined``) to one semantic group endpoint.
    Repeated appearances of one identity are deduplicated in first-mention order.
    A single declared person-group noun (``the crew ... they``) is also one
    valid collective referent even though its member list has one group entity.
    """

    prior = [
        reading
        for reading in readings
        if reading.sentence_index < upto and not reading.assumption
    ]
    def is_subject(reading: Reading, candidate: Unit) -> bool:
        return any(
            obligation.need == "subject"
            and obligation.met
            and obligation.target is candidate
            for verb in reading.units
            if verb.sense() == "verb"
            for obligation in verb.obligations()
        )

    members: list[str] = []
    targets: dict[str, Unit] = {}
    for reading in prior:
        for candidate in reading.units:
            # Possessive condensation retains the original unit. Only
            # recover a holder selected by this source, never its object.
            if reading.sentence_index == member_source and candidate.features.get("owner_antecedent"):
                owner = reference_from_unit(candidate).owner
                if owner and owner.resolved and not owner.described and owner.head in group_entities:
                    candidate = candidate.features["owner_antecedent"]
            lemma = candidate.features.get(
                "lemma", candidate.features.get("fold", "")
            )
            if candidate.features.get("class_location") or candidate.features.get("local_binder"):
                continue
            eligible = False
            if candidate.sense() == "name":
                eligible = lemma in group_entities
            # In a coordinated holding only the last noun may be the
            # syntactic subject. The selected source states both members.
            elif candidate.sense() == "noun" and (
                reading.sentence_index == member_source or is_subject(reading, candidate)
            ):
                eligible = (
                    lemma in group_entities
                    and is_referential_entity(
                        reading,
                        candidate,
                        reg,
                        bare_reference_category="bare_entity_reference",
                    )
                )
            if not eligible:
                continue
            if lemma not in targets:
                members.append(lemma)
                targets[lemma] = candidate

    # Any named mention which is neither a subject nor a quantitative relation
    # participant is an unresolved rival discourse entity. Do not silently
    # omit it from "they".
    unresolved_names = {
        candidate.features.get(
            "lemma", candidate.features.get("fold", "")
        )
        for reading in prior
        for candidate in reading.units
        if candidate.sense() == "name"
        and not candidate.features.get("class_location") and not candidate.features.get("local_binder")
        and candidate.features.get(
            "lemma", candidate.features.get("fold", "")
        ) not in targets
        and reading.sentence_index not in relation_sentences
    }
    if unresolved_names:
        return None
    if len(members) >= 2:
        return tuple(members), tuple(targets[name] for name in members)
    if len(members) == 1 and reg.word_in_category(members[0], "persongroup"):
        return tuple(members), (targets[members[0]],)
    return None


_subject_group = subject_group


def _anchor_unnamed_possessor(readings, reading, determiner) -> bool:
    """Retain a consistent local possessor when no antecedent is available.

    This licenses only the governed noun's identity, never a standalone
    pronoun slot or an invented named owner. Callers must first exclude actual
    discourse candidates (or establish external speech deixis).
    """
    owned_units = [unit for unit in reading.units
                   if unit.features.get("owner_ref_uid") == determiner.uid]
    if not owned_units:
        return False
    lemma = determiner.features.get("lemma", determiner.features.get("fold", ""))
    prior = {
        reference.owner
        for earlier in readings if earlier.sentence_index <= reading.sentence_index
        for unit in earlier.units
        if (earlier.sentence_index < reading.sentence_index or unit.span < determiner.span)
        for reference in [reference_from_unit(unit)]
        if reference.owner is not None and reference.owner.head == lemma
        and reference.owner.utterance_anchor is not None
    }
    if len(prior) > 1:
        return False
    owner = next(iter(prior)) if prior else ReferenceIdentity(
        lemma, utterance_anchor=(reading.sentence_index, determiner.uid))
    changed = False
    for owned in owned_units:
        if owned.features.get("owner_reference") == owner.to_dict():
            continue
        reading.record(
            "anchor-unnamed-possessor", owned,
            {"owner_reference": owner.to_dict(), "owner_resolved": True},
            f"{owned.surface!r} retains a document-local unnamed possessor; "
            "no named antecedent is asserted",
        )
        changed = True
    return changed


def _total_participants(
    doc: Document, sentence: int, unit: Unit, reg: Registry, rosters: dict[frozenset[str], int],
) -> tuple[frozenset[str], str | None, int | None]:
    """Resolve the prior group and, for an omitted item, its single holding ratio."""
    possessive = reg.word_in_category(unit.features.get("fold", ""), "plural_possessive_determiner")
    totals = [
        fact for result in doc.rule_results.get(sentence, ())
        for fact in result.facts if isinstance(fact, GroupTotal)
        and (possessive or fact.members == ())
        and (any(slot is unit for slot in result.match.slots.values())
             or (fact.members == () and unit.uid in fact.provenance.footprint
                 and fact.scope == unit.features.get("lemma", unit.features.get("fold"))))
    ]
    measures = {t.measure for t in totals}
    if not measures:
        return (next(iter(rosters)) if len(rosters) == 1 else frozenset()), None, None
    if len(measures) != 1:
        return frozenset(), None, None
    measure, = measures
    # Repeated evidence for the same roster cannot change its membership.
    # Recovering an omitted item is stricter and requires one source.
    groups = dict(rosters)
    for relation in doc.store.by_kind(Relation):
        source = relation.provenance
        if (source.sentence >= sentence or source.assumption or source.modal
                or not relation.measure or relation.subject_ref.described
                or relation.standard_ref.described or relation.standard_members):
            continue
        if measure and _resolve_measure_against(relation.measure, measures, reg) not in measures:
            continue
        members = frozenset((relation.subject, relation.standard))
        if len(members) == 2:
            groups.setdefault(members, source.sentence)

    candidates = []
    for ratio in doc.store.by_kind(AllocationRatio):
        if not all(compatible_holding(total, ratio, reg) for total in totals):
            continue
        members = frozenset((ratio.first, ratio.second))
        if measure:
            groups[members] = ratio.provenance.sentence
        else:
            candidates.append(deixis.Referent(
                deixis.DISCOURSE, ratio.key(), (members, ratio.resource),
                sentence=ratio.provenance.sentence,
            ))
            groups.pop(members, None)
    # A different roster competes with a proposed recovery. No roster
    # or comparison alone can supply an omitted resource.
    if measure or candidates:
        candidates.extend(
            deixis.Referent(deixis.DISCOURSE, tuple(sorted(group)), (group, None), sentence=index)
            for group, index in groups.items()
        )
    winner = deixis.resolve(
        candidates, deixis.Origo(sentence=sentence, span=unit.span),
        deixis.constant, dimension=deixis.DISCOURSE,
        journal=doc.log.journal, source="total-participants",
    )
    if winner is None:
        return frozenset(), None, None
    members, resource = winner.payload
    return members, resource, winner.sentence


def _additional_batch(document, reg, facts, prior):
    """Find the head of a separately counted additional acquisition.

    An earlier acquisition still competes unless the same participant has
    already supplied its own adjacent outcome. The additional marker and
    count must both belong to the match that supplied the new quantity.
    """
    current = [f for f in facts if f.provenance.sentence == prior]
    if len(current) != 1 or not isinstance(current[0], Quantity):
        return None
    whole = current[0]
    for fact in facts:
        if (not isinstance(fact, Quantity) or fact.provenance.assumption
                or (fact.entity, fact.measure) != (whole.entity, whole.measure)
                or not reg.word_in_category(fact.verb, "batch_acquisition_verb")):
            return None
        if fact is whole:
            continue
        if not any(
            row.kind in {"batch-discard", "batch-classify"}
            and row.entity == fact.entity and not row.provenance.assumption
            and row.provenance.sentence == fact.provenance.sentence + 1 < prior
            for row in document.store.by_kind(BatchEvidence)
        ):
            return None
    for result in document.rule_results.get(prior, ()):
        if whole not in result.facts:
            continue
        units = [u for u in result.match.slots.values() if isinstance(u, Unit)]
        if (any(reg.word_in_category(u.surface.casefold(), "batch_additional_marker") for u in units)
                and any(u.features.get("value") == whole.value for u in units)):
            return whole
    return None


def _partitive_candidates(readings, reading, unit, reg, document):
    """Bind a numerical partitive to one explicitly introduced whole.

    The prior field must supply one open collection in the preceding
    sentence. In particular a name cannot stand in for a stock,
    and a numerical measure is not the material that it measures.
    """
    if reg is None or document is None or not reg.word_in_category(
        unit.surface.casefold(), "pool_pronoun"
    ):
        return None
    index = reading.units.index(unit)
    if index < 2:
        return None
    amount, prep = reading.units[index - 2:index]
    if (amount.features.get("value_kind") not in {"count", "fraction"}
            or not reg.word_in_category(prep.surface.casefold(), "partitive")):
        return None
    plural = reg.word_in_category(unit.surface.casefold(), "plural_object_pronoun")
    if plural:
        # An attributive partitive has an overt predicate. Other plural
        # pronouns can instead be participants in a shared action.
        if index + 1 >= len(reading.units) or not reg.word_in_category(
            reading.units[index + 1].surface.casefold(), "copula"
        ):
            return None
    elif amount.features.get("value_kind") != "fraction":
        return None
    prior = reading.sentence_index - 1
    facts = [
        f for f in document.store.facts
        if isinstance(f, (Quantity, RegionEvidence))
        and f.provenance.sentence <= prior
    ]
    additional = None
    if (plural and amount.features.get("value_kind") == "fraction"
            and any(reg.word_in_category(u.surface.casefold(), "factive_observation_verb")
                    for u in reading.units[:index - 2])):
        additional = _additional_batch(document, reg, facts, prior)
    if additional is None and (len(facts) != 1 or facts[0].provenance.sentence != prior):
        return {} if plural or any(isinstance(f, RegionEvidence) for f in facts) else None
    whole = additional or facts[0]
    if whole.provenance.assumption or document.store.collisions:
        return {}
    if plural and isinstance(whole, Quantity):
        head = whole.measure
    elif (not plural and isinstance(whole, RegionEvidence)
          and whole.stage == "opening" and whole.quantity):
        head = whole.material
    else:
        return {} if plural else None
    mentions = [
        noun for source in readings if source.sentence_index == prior
        for noun in source.units if noun.sense() == "noun"
        and noun.features.get("lemma") == head
        and (not plural or (noun.features.get("number") == "plural"
                            and (additional or noun.features.get("value") == whole.value)))
    ]
    if len(mentions) != 1:
        return {}
    identity = reference_from_unit(mentions[0])
    return {identity: (prior, mentions[0])} if identity.resolved else {}


def _liability_candidates(reading, unit, document):
    """A settlement points to a specific account. Payment requires actual debt."""
    if not unit.features.get("liability_reference"):
        return None
    if document is None:
        return {}
    index = reading.sentence_index
    uses = [
        entry for hit in document.rule_results.get(index, ())
        if hit.match.slots.get("liability") is unit
        for entry in hit.facts if isinstance(entry, AccountEntry)
    ]
    if len(uses) != 1 or reading.assumption or document.store.collisions:
        return {}
    use, = uses
    position = (index, int(use.position))
    prior = [
        entry for entry in document.store.by_kind(AccountEntry)
        if (entry.provenance.sentence, int(entry.position)) < position
    ]
    openings = [e for e in prior if e.kind in {"limit", "liability"}]
    if len(openings) != 1:
        return {}
    opening, = openings
    owner = opening.entity
    if (not owner or opening.value is None or use.provenance.assumption
            or any(e.provenance.assumption or any(
                name and name != owner for name in (e.entity, e.owner, e.reference_owner)
            ) or e.measure and e.measure != opening.measure for e in (*prior, use))):
        return {}
    source = opening
    draws = [e for e in prior if e.is_draw]
    if use.kind == "settlement":
        if len(prior) != 1 or opening.provenance.sentence != index - 1:
            return {}
    elif opening.kind == "limit":
        if (len(draws) != 1 or draws[0].entity != owner
                or draws[0].provenance.sentence <= opening.provenance.sentence):
            return {}
        source, = draws
    elif draws:
        return {}
    sentence = source.provenance.sentence
    mentions = [
        target for hit in document.rule_results.get(sentence, ())
        if source in hit.facts
        if (target := hit.match.slots.get("account") or hit.match.slots.get("amount"))
    ]
    if len(mentions) != 1:
        return {}
    return {source.key(): (sentence, mentions[0])}


def _relative_sale_candidates(readings, reading, unit, reg, document):
    """The object of a relative sale quote continues an adjacent unit cost.

    Keep an empty field on a missing or contested cost. Falling back to
    a person's name here would turn the seller into the product.
    """
    if (reg is None or document is None
            or not reg.word_in_category(unit.features.get("lemma", ""), "third_person_object_pronoun")):
        return None
    index = reading.sentence_index
    # Restrict the continuation to a pronoun bound by the quote itself.
    # An unrelated pronoun in a neighbouring clause retains its own field.
    if not any(
        isinstance(fact, CommercialTerm) and fact.basis == "sale-factor"
        for result in document.rule_results.get(index, ())
        if any(slot is unit for slot in result.match.slots.values())
        for fact in result.facts
    ):
        return None
    terms = document.store.by_kind(CommercialTerm)
    costs = [t for t in terms if t.basis == "unit-cost" and t.provenance.sentence < index]
    if (len(costs) != 1 or costs[0].provenance.sentence != index - 1
            or costs[0].provenance.assumption or document.store.collisions
            or reading.assumption):
        return {}
    mentions = [
        u for r in readings if r.sentence_index == index - 1 for u in r.units
        if u.sense() == "noun" and u.features.get("lemma") == costs[0].item
    ]
    if len(mentions) != 1:
        return {}
    identity = reference_from_unit(mentions[0])
    return {identity: (index - 1, mentions[0])} if identity.resolved else {}


def _commit_reference(reading, unit, target, *, reflexive=False) -> bool:
    """Apply one validated link and any dependent ownership through the trace."""
    updated = [Obligation(ob.role, ob.need, target=target, optional=ob.optional)
               if ob.need == "refers" and not ob.met else ob for ob in unit.obligations()]
    if reflexive:
        reading.record("bind-reflexive", unit, {"obligations": updated},
                       f"{unit.surface!r} -> governing clause subject")
        return False
    identity = reference_from_unit(target)
    lemma = identity.head if identity.resolved else target.features.get(
        "lemma", target.features.get("fold", ""))
    reading.record("bind-discourse", unit, {"obligations": updated},
                   f"{unit.surface!r} -> {lemma!r} (strictly resolved antecedent in document)")
    owner_bound = False
    for owned in reading.units:
        if owned.features.get("owner_ref_uid") != unit.uid:
            continue
        if (owned.features.get("owner") == lemma and owned.features.get("owner_resolved")
                and owned.features.get("owner_reference") == identity.to_dict()):
            continue
        reading.record("bind-possessive-owner", owned,
                       {"owner": lemma, "owner_resolved": True,
                        "owner_reference": identity.to_dict()},
                       f"owner of {owned.surface!r} resolves through {unit.surface!r} to {lemma!r}")
        owner_bound = True
    return owner_bound


def _nominal_participant(noun, reg):
    """Eligibility belongs to the referent, independently of its inflection."""
    if noun.sense() != "noun" or reg.unit_in_category(noun, "invariant_unit_label"):
        return False
    if reg.unit_in_category(noun, "mass_quantity_noun") and not noun.sub_sense():
        return False
    return (bool(noun.features.get("number_options")) or reg.unit_in_category(noun, "person")
            or reg.unit_in_category(noun, "counted_holding_item"))


def _holding_owner(prior, noun, reg):
    """Only the linked subject of a possession can supply a missing owner."""
    for verb in prior.units:
        if verb.sense() != "verb" or not reg.unit_in_category(verb, "possession_state"):
            continue
        links = {o.need: o.target for o in verb.obligations() if isinstance(o.target, Unit)}
        if links.get("dobj") is noun and "subject" in links:
            return reference_from_unit(links["subject"])
    return None


def _restricted_nominal_scope(reading, reg):
    return any(u.sense() == "preposition" or reg.unit_in_category(u, "timeperiod")
               for u in reading.units)


def _quantity_actor(reading, unit, reg):
    """A plural theme cannot become the agent of its own collection or transfer."""
    for verb in reading.units:
        if verb.sense() != "verb" or not any(o.need == "subject" and o.target is unit
                                              for o in verb.obligations()):
            continue
        if any(reg.unit_in_category(verb, category) for category in
               ("quantity_event_verb", "collection_recording_verb", "retention_action")):
            return True
        if reg.unit_in_category(verb, "possession_state") and reading.text.rstrip().endswith("?"):
            return any(u.sense() == "noun" for u in reading.units[:reading.units.index(unit)])
    return False


def _number_antecedents(readings, reading, unit, reg, *, ignore_agreement=False):
    """Continue an introduced individual or collection.

    Keep introductions separate, including two with the same description.
    A definite continuation is not a new introduction. A class predicate, a
    distributive binder and a measured unit do not introduce participants.
    """
    pronoun = unit.sense() == "pronoun"
    query = None if pronoun else reference_from_unit(unit)
    if query and not query.resolved:
        return None
    required = unit.features.get("number")
    actor = pronoun and _quantity_actor(reading, unit, reg)
    candidates = []
    visible = visible_person_readings(readings, reading)
    for prior in visible:
        if prior.sentence_index >= reading.sentence_index or prior.native_operand:
            continue
        if any(u.sense() == "modal" or reg.unit_in_category(u, "negation")
               for u in prior.units):
            continue
        for index, noun in enumerate(prior.units):
            if noun.sense() != "noun" or noun.features.get("local_binder"):
                continue
            if (reg.unit_in_category(noun, "invariant_unit_label")
                    or noun.features.get("number_conflict")
                    or _in_reported_or_quoted_speech(prior, noun, reg)):
                continue
            ref = reference_from_unit(noun)
            if query and query.owner and ref.head == query.head:
                if _restricted_nominal_scope(prior, reg) or _restricted_nominal_scope(reading, reg):
                    continue
                if not ref.owner:
                    owner = _holding_owner(prior, noun, reg)
                    if owner is None or not owner.resolved:
                        continue
                    ref = replace(ref, owner=owner)
                if any(prior.sentence_index < r.sentence_index < reading.sentence_index
                       and any(reg.unit_in_category(v, "quantity_event_verb")
                               and any(o.need == "dobj" and isinstance(o.target, Unit)
                                       and reference_from_unit(o.target).head == query.head
                                       for o in v.obligations())
                               and any(o.need == "subject" and isinstance(o.target, Unit)
                                       and constrains(query.owner, reference_from_unit(o.target))
                                       for o in v.obligations())
                               for v in r.units if v.sense() == "verb")
                       for r in visible):
                    continue
            if query and (ref.head != query.head or ref.resolved and not constrains(query, ref)):
                continue
            marker = prior.units[index - 1] if index else None
            if marker and marker.sense() == "quantifier":
                continue
            if not (noun.features.get("value_kind") == "count" or noun.features.get("owner")
                    or noun.features.get("label") or marker and marker.sense() == "article"):
                continue
            if noun.features.get("value") == 0:
                continue
            # A progressive auxiliary can share the lexical verb's object
            # link. Only a purely predicative complement is excluded.
            if (any(ob.need == "dobj" and ob.target is noun
                    for v in prior.units if reg.unit_in_category(v, "copula")
                    for ob in v.obligations())
                    and noun not in _participant_arguments(prior.units, reg)):
                continue
            if any(s["kind"] in {"antecedent", "plural-agreement"}
                   for s in noun.features.get("number_sources", ())):
                continue
            if not _nominal_participant(noun, reg):
                continue
            if actor and not reg.unit_in_category(noun, "quantity_event_participant"):
                continue
            number = noun.features.get("number")
            if not ignore_agreement and required and number and required != number:
                continue
            if (not ignore_agreement and pronoun and number and ref.resolved
                    and not compatible_mentions(noun, [unit.surface], reg)):
                continue
            if (marker and reg.unit_in_category(marker, "definite_article")
                    and any(constrains(ref, reference_from_unit(c.payload))
                            and c.payload.features.get("number") == number
                            for c in candidates)):
                continue
            if not ref.resolved or not number:
                block = "no licensed number-compatible antecedent"
            else:
                block = None
            candidates.append(deixis.Referent(
                dimension=deixis.DISCOURSE, key=(ref.binding_key(), prior.sentence_index, noun.uid),
                sentence=prior.sentence_index, span=noun.span, payload=noun, binding_block=block,
            ))
    return candidates or None


def _event_object(readings, reading, index, reg, journal, document):
    """Resolve a theme without treating an indirect object as transferred goods."""
    unit = reading.units[index]
    if not (reg.unit_in_category(unit, "plural_object_pronoun")
            or reg.unit_in_category(unit, "singular_inanimate_pronoun")):
        return None
    verb = next((v for v in reading.units if v.sense() == "verb"
                 and reg.unit_in_category(v, "quantity_event_verb")
                 and any(o.need == "dobj" and o.target is unit for o in v.obligations())), None)
    if verb is None or _in_reported_or_quoted_speech(reading, unit, reg):
        return None
    tail = [u for u in reading.units[index + 1:] if u.sense() != "punct"]
    if (len(tail) == 2 and reg.unit_in_category(verb, "transfer_out")
            and reg.unit_in_category(tail[0], "distribution_destination") and tail[1].sense() == "name"
            and any(o.need == "object" and o.target is tail[1] for o in tail[0].obligations())):
        reading.record("transfer-recipient", unit, {"transfer_recipient": tail[1].features["lemma"]},
                       "the destination belongs to this transfer")
    elif any(u.sense() != "time" and not reg.unit_in_category(u, "group_total_quantifier") for u in tail):
        return None
    linked = _continue_number(readings, reading, unit, reg, journal, document)
    if linked:
        return True
    if unit.features.get("nominal_choice"):
        return True
    # An incompatible number cannot make a participant the object of
    # their own activity, or license ignoring a possible change.
    rivals = _number_antecedents(readings, reading, unit, reg, ignore_agreement=True)
    if not rivals:
        return linked
    measures = tuple(sorted({c.payload.features["lemma"] for c in rivals}))
    reading.record("unresolved-event-object", unit, {"possible_objects": measures},
                   "no unique compatible object for this change")
    return True


def _competing_collections(readings, reading, unit, group, store, reg):
    """Exclude measured objects only for a question explicitly asking about their holders.

    The roster must already be independently grounded. A matching holding
    can distinguish the two roles, never supply a missing roster.
    """
    members, targets = group
    candidates = [c for c in _number_antecedents(readings, reading, unit, reg) or ()
                  if c.payload not in targets and not c.binding_block]
    if store is None or not candidates:
        return candidates
    if any(reg.unit_in_category(u, "age_state_descriptor") for u in reading.units):
        # Dated ages identify the perspective of this projection. Keep
        # competing animate participants and any separately dated subject.
        dated = {a.entity for a in store.by_kind(AgeAtYear)}
        if dated.intersection(members):
            return [c for c in candidates if reg.unit_in_category(c.payload, "quantity_event_participant")
                    or reference_from_unit(c.payload).head in dated]
    selected = match_ask(reading, reg, store=store)
    if not selected:
        return candidates
    rule, query, match = selected
    if not query.get("require_discourse_group") or not any(
            slot is unit and rule.resolves.get("holders") == f"{{{name}.group_members}}"
            for name, slot in match.slots.items()):
        return candidates
    # Use the actual object link. Another mention of the same noun in
    # the same sentence may play a different role.
    holders = {(q.provenance.sentence, q.entity) for q in store.by_kind(Quantity)
               if q.entity in members and q.measure == query.get("measure")
               and q.verb == query.get("verb")
               and (q.measure_qualifier or "") == query.get("measure_qualifier", "")}
    joint = {(g.provenance.sentence, uid) for g in store.by_kind(GroupClaim)
             if g.polarity and set(g.members) == set(members) and g.measure == query.get("measure")
             and g.verb == query.get("verb") and not query.get("measure_qualifier")
             for uid in g.provenance.footprint}
    objects = set()
    for prior in readings:
        for verb in prior.units:
            if verb.sense() != "verb" or verb.features.get("lemma") != query.get("verb"):
                continue
            links = {o.need: o.target for o in verb.obligations() if isinstance(o.target, Unit)}
            obj, subject = links.get("dobj"), links.get("subject")
            if not obj or obj.features.get("lemma") != query.get("measure"):
                continue
            if ((prior.sentence_index, obj.uid) in joint
                    or subject and (prior.sentence_index, subject.features.get("lemma")) in holders):
                objects.add(obj)
    return [c for c in candidates if c.payload not in objects]


def _continue_number(readings, reading, unit, reg, journal, document=None):
    """Return None outside this construction, False on a blocked reference."""
    if not reading.sentence_index or _in_reported_or_quoted_speech(reading, unit, reg):
        return None
    candidates = _number_antecedents(readings, reading, unit, reg)
    if candidates is None:
        return None
    # A definite description can inherit unanimous plural morphology.
    # Even the union would be plural. This does not select an identity or
    # license a pronoun. Multiple singulars could instead denote a group.
    if (unit.sense() == "noun" and len(candidates) > 1
            and all(not c.binding_block and c.payload.features.get("number") == "plural"
                    for c in candidates)):
        by_sentence = {r.sentence_index: r for r in readings}
        sources = tuple(number_source(by_sentence[c.sentence], c.payload, "plural-agreement", "plural")
                        for c in candidates)
        reading.record("continue-noun-number", unit, {
            "number": "plural", "number_sources": (*unit.features["number_sources"], *sources),
        }, "all compatible mentions are plural, identity remains open")
        return True
    winner = deixis.resolve(
        candidates, deixis.Origo(sentence=reading.sentence_index, span=unit.span),
        dimension=deixis.DISCOURSE, journal=journal, source="nominal-number",
    )
    if not winner and unit.sense() == "pronoun":
        winner = choose_reference(document, reading, unit, candidates)
    if not winner:
        return False
    return _commit_number(readings, reading, unit, winner)


def _commit_number(readings, reading, unit, winner):
    prior = next(r for r in readings if r.sentence_index == winner.sentence)
    noun = winner.payload
    number = noun.features["number"]
    sources = unit.features.get("number_sources", ())
    reading.record("continue-noun-number", unit, {
        "number": number, "number_sources": (*sources, number_source(prior, noun, "antecedent", number)),
    }, f"{unit.surface!r} continues {number} {noun.surface!r} in sentence {prior.sentence_index}")
    if unit.sense() == "pronoun":
        _commit_reference(reading, unit, noun)
    return True


def _bind_discourse(
    readings: list[Reading],
    journal: deixis.Journal | None = None,
    reg: Registry | None = None,
    document: Document | None = None,
    structural_pronouns: tuple[Unit, ...] = (),
    only_pronouns: tuple[Unit, ...] = (),
    plural_group_sentence: int | None = None,
    group_entities: frozenset[str] = frozenset(),
    relation_sentences: frozenset[int] = frozenset(),
    group_scopes: tuple = (),
    question_store: FactStore | None = None,
    allowed_origo_roles: frozenset[str] | None = None,
) -> set[int]:
    """Resolve accessible participants jointly, preserving explicit local owners.

    Ordinary names and nominal participants compete without a recency preference.
    Question assumptions can supply a nearer antecedent. Group and utterance
    references keep their own evidence paths. Return changed sentence indexes.
    """
    changed: set[int] = set()
    for reading in readings:
        owner_bound = False
        pending = {}
        reflexives = []
        for index, unit in enumerate(reading.units):
            if (reg and unit.features.get("number_options") and unit.sense() == "noun"
                    and not only_pronouns and not unit.features.get("local_binder")
                    and not any(s["kind"] in {"antecedent", "plural-agreement", "confirmed"}
                                for s in unit.features.get("number_sources", ()))
                    and "value" not in unit.features and not unit.features.get("number_conflict")
                    and (unit.features.get("owner")
                         or index and reg.unit_in_category(reading.units[index - 1], "definite_article"))):
                continued = _continue_number(readings, reading, unit, reg, journal)
                if continued:
                    changed.add(reading.sentence_index)
                elif (continued is None and document and not unit.features.get("number")
                      and reference_from_unit(unit).resolved and _nominal_participant(unit, reg)
                      and not _in_reported_or_quoted_speech(reading, unit, reg)
                      and any(o.need == "subject" and o.target is unit for v in reading.units
                              if v.sense() == "verb" for o in v.obligations())
                      and confirm_number(document, reading, unit)):
                    changed.add(reading.sentence_index)
            pair = (unit.sense() == "noun" and document is not None and reg is not None
                    and reg.word_in_category(unit.features.get("lemma", ""), "discourse_pair_noun"))
            if unit.features.get("local_binder") or (unit.sense() != "pronoun" and not pair):
                continue
            if only_pronouns and all(unit is not pronoun for pronoun in only_pronouns):
                continue
            if any(unit is pronoun for pronoun in structural_pronouns):
                continue
            # The selector owns this reference. A second nominal decision
            # would compete with the choice of lot or current balance.
            if (reg and document and reg.unit_in_category(unit, "pool_pronoun")
                    and any(unit.uid in hit.match.consumed
                            and any(isinstance(f, (CollectionClaim, FractionQuantity, TotalityEvent))
                                    for f in hit.facts)
                            for hit in document.rule_results.get(reading.sentence_index, ()))):
                continue
            if unit.features.get("nominal_choice") or unit.features.get("possible_objects"):
                # A later pass (including a question) cannot reinterpret this tie.
                continue
            # Group reference requires evidence for the current scope. Subject
            # and object pronouns expose plural agreement directly; a plural
            # possessive determiner such as ``their`` agrees with its governed
            # noun instead, so its pack category carries the group signal.
            # Premise pronouns retain the established definitive-or-decline
            # behavior.
            lemma = unit.features.get("lemma", unit.features["fold"])
            # Indefinite pronouns ("someone", "everyone", "nobody", "nothing",
            # "something", ...) are self-anchored and never anaphorically bind
            # to a prior discourse entity.
            if reg is not None and reg.word_in_category(lemma, "indefinite_pronoun"):
                continue
            # Clause-local reflexive pronouns ("himself", "herself", "myself",
            # "yourself", "itself", "themselves") bind strictly to the unique
            # bound subject of their governing clause, never cross-sentence.
            if reg is not None and reg.word_in_category(lemma, "reflexive_pronoun"):
                link = reflexive_link(reading, unit)
                if link and any(o.need == "refers" and not o.met for o in unit.obligations()):
                    # A roster is a plural anchor. A structural sentinel alone
                    # supplies neither a participant nor its number.
                    anchored = next((o.target for o in link.subject.obligations()
                                     if o.need == "refers" and o.met), None)
                    if (isinstance(anchored, tuple)
                            and reg.unit_in_category(unit, "plural_reflexive_reference")):
                        _commit_reference(reading, unit, anchored, reflexive=True)
                        changed.add(reading.sentence_index)
                    else:
                        reflexives.append(link)
                continue
            # An owned subject may only just have become referential.
            # Give construction-local links to that subject a turn before
            # a later free possessive can bind to a prior discourse entity.
            # Governed owners can still resolve together in this pass.
            if (owner_bound and document is not None and reg is not None
                    and reg.word_in_category(lemma, "possessive_determiner")
                    and not any(u.features.get("owner_ref_uid") == unit.uid for u in reading.units)):
                continue
            # First-/second-person possessive determiners are anchored by the
            # speech situation, not by an earlier noun phrase.  Their governed
            # noun deliberately retains the surface owner (``my task``), while
            # the pronoun's ordinary ``refers`` obligation becomes optional so
            # a valid deictic phrase is not reported as a discourse defect.
            # It deliberately remains UNBOUND: ``my`` must not thereby become
            # a resolved entity slot and let a prefix rule ignore its noun.
            if (
                reg is not None
                and (
                    reg.word_in_category(
                        lemma, "externally_deictic_possessive_determiner"
                    )
                    or reg.word_in_category(lemma, "deictic_possessive_pronoun")
                )
            ):
                obligations = unit.obligations()
                updated = list(obligations)
                deictic_changed = False
                for index, obligation in enumerate(obligations):
                    if (
                        obligation.need != "refers"
                        or obligation.met
                        or obligation.optional
                    ):
                        continue
                    updated[index] = Obligation(
                        obligation.role,
                        obligation.need,
                        target=None,
                        optional=True,
                    )
                    deictic_changed = True
                if deictic_changed:
                    reading.record(
                        "bind-deictic-possessive",
                        unit,
                        {"obligations": updated},
                        f"{unit.surface!r} is anchored by the speech situation",
                    )
                    changed.add(reading.sentence_index)
                if _anchor_unnamed_possessor(readings, reading, unit):
                    changed.add(reading.sentence_index)
                continue
            partitive = None if pair else _partitive_candidates(readings, reading, unit, reg, document)
            if (reg and partitive is None and document and not pair
                    and any(o.need == "refers" and not o.met for o in unit.obligations())):
                linked = _event_object(readings, reading, index, reg, journal, document)
                if linked is not None:
                    if linked:
                        changed.add(reading.sentence_index)
                    continue
            group_reference = partitive is None and reg is not None and (
                pair or (
                    unit.features.get("number") == "plural"
                    and reg.word_in_category(
                        lemma,
                        "discourse_referential_group_pronoun",
                    )
                )
                or reg.word_in_category(lemma, "plural_possessive_determiner")
            )
            if group_reference and reg is not None:
                scopes = document.group_readings.values() if document else group_scopes
                rosters = {frozenset(s.members): s.sentence for s in scopes if s.members
                           and s.sentence < reading.sentence_index
                           and not readings[s.sentence].assumption}
                member_source = None
                recovered_measure = None
                if document and plural_group_sentence != reading.sentence_index:
                    participants, recovered_measure, member_source = _total_participants(
                        document, reading.sentence_index, unit, reg, rosters)
                elif rosters:
                    participants = next(iter(rosters)) if len(rosters) == 1 else frozenset()
                else:
                    participants = group_entities
                group = _subject_group(
                    readings, reading.sentence_index, reg, participants, relation_sentences, member_source,
                ) if participants else None
                if group and rosters and (frozenset(group[0]) != participants or pair and len(group[0]) != 2):
                    group = None
                if group is not None:
                    members, targets = group
                    # An explicit roster and a separately counted collection
                    # are competing readings of a plural subject.
                    if (reg.unit_in_category(unit, "discourse_subject_group_pronoun")
                            and any(o.need == "refers" and not o.met for o in unit.obligations())):
                        competing = _competing_collections(readings, reading, unit, group, question_store, reg)
                        if member_source is not None:
                            # A total linked to a particular relation or ratio
                            # refers to its holders, not their owned resources.
                            resources = {(sentence, uid)
                                         for sentence, rows in document.rule_results.items()
                                         if sentence < reading.sentence_index
                                         for row in rows for total in row.facts
                                         if isinstance(total, GroupTotal)
                                         and any(u.uid in total.provenance.footprint
                                                 and u.features.get("referent_group") == members
                                                 for u in readings[sentence].units)
                                         for uid in total.provenance.footprint}
                            competing = [c for c in competing
                                         if (c.sentence, c.payload.uid) not in resources
                                         and not (c.sentence == member_source
                                                  and c.payload.features.get("owner") in members)]
                        if competing:
                            roster = deixis.Referent(deixis.DISCOURSE, members, targets)
                            winner = choose_reference(document, reading, unit, competing, roster)
                            deixis.resolve(
                                [winner] if winner else [*competing, roster],
                                deixis.Origo(sentence=reading.sentence_index, span=unit.span),
                                dimension=deixis.DISCOURSE, journal=journal, source="nominal-number",
                            )
                            if not winner:
                                continue
                            if winner is not roster:
                                _commit_number(readings, reading, unit, winner)
                                changed.add(reading.sentence_index)
                                continue
                    if not rosters and not pair:
                        people = tuple(m for m, target in zip(members, targets)
                                       if target.sense() == "name" or reg.unit_in_category(target, "person"))
                        if 2 <= len(people) < len(members):
                            # Preserve competing rosters without binding a pronoun
                            # to the union. Explicit coordination takes priority.
                            choices = (people, members)
                            if unit.features.get("referent_group_candidates") != choices:
                                reading.record("competing-discourse-groups", unit,
                                               {"referent_group_candidates": choices},
                                               "both a personal group and a wider group are available")
                                changed.add(reading.sentence_index)
                            continue
                    obligations = unit.obligations()
                    updated = list(obligations)
                    group_changed = pair and unit.features.get("referent_group") != members
                    for index, obligation in enumerate(obligations):
                        if obligation.need != "refers" or obligation.met:
                            continue
                        updated[index] = Obligation(
                            obligation.role,
                            obligation.need,
                            target=targets,
                            optional=obligation.optional,
                        )
                        group_changed = True
                    if group_changed:
                        reading.record(
                            "bind-discourse-group",
                            unit,
                            {
                                "obligations": updated,
                                "referent_group": members,
                                **({"referent_measure": recovered_measure} if recovered_measure else {}),
                            },
                            f"{unit.surface!r} -> {list(members)!r} "
                            "(unique prior fact-backed discourse group)",
                        )
                        changed.add(reading.sentence_index)
                    continue
                if pair:
                    continue
            # Direct 1st/2nd-person origo binding (Bühler's PERSON dimension):
            # I/me -> speaker, we/us -> speaker_group, you -> addressee.
            # Suppressed inside quoted/reported speech where speaker shifts.
            # In questions, bind only when the same origo role already appeared
            # in a premise reading (leaving rhetorical "can we safely say"
            # questions untouched).
            origo_role = _origo_role_for_pronoun(unit, reg)
            if origo_role is not None:
                if (
                    (allowed_origo_roles is None or origo_role in allowed_origo_roles)
                    and not _in_reported_or_quoted_speech(reading, unit, reg)
                ):
                    is_question = reading.text.rstrip().endswith("?")
                    origo_target = _ORIGO_UNITS[origo_role]
                    role_in_premises = (not is_question) or any(
                        not r.text.rstrip().endswith("?")
                        and any(
                            _origo_role_for_pronoun(u, reg) == origo_role
                            and any(ob.need == "refers" and ob.target is origo_target for ob in u.obligations())
                            for u in r.units
                        )
                        for r in readings
                    )
                    if role_in_premises:
                        obligations = unit.obligations()
                        new_obs = list(obligations)
                        bound_origo = False
                        for oi, ob in enumerate(obligations):
                            if ob.need == "refers" and not ob.met:
                                new_obs[oi] = Obligation(ob.role, ob.need, target=origo_target, optional=ob.optional)
                                bound_origo = True
                        if bound_origo:
                            reading.record(
                                "bind-origo",
                                unit,
                                {"obligations": new_obs},
                                f"{unit.surface!r} -> {origo_role!r} (direct utterance origo participant)",
                            )
                            changed.add(reading.sentence_index)
                # Direct 1st/2nd-person pronouns (I/me/we/us/you) never fall
                # through to 3rd-person textual antecedent binding ("Tom ... I").
                continue
            if (reg and partitive is None
                    and (reg.unit_in_category(unit, "nonpersonal_subject_pronoun")
                         or reg.unit_in_category(unit, "discourse_subject_group_pronoun"))
                    and any(ob.need == "refers" and not ob.met for ob in unit.obligations())
                    and (any(ob.need == "subject" and ob.target is unit
                             for verb in reading.units if verb.sense() == "verb" for ob in verb.obligations())
                         or index == 1 and reading.text.rstrip().endswith("?")
                         and reg.unit_in_category(reading.units[0], "copula"))):
                linked = _continue_number(readings, reading, unit, reg, journal, document)
                if linked is not None:
                    if linked:
                        changed.add(reading.sentence_index)
                    continue
            # A direct plural pronoun cannot fall back to one singular
            # antecedent. A possessive `their` has singular agreement on its
            # governed noun in the current representation, so when no group is
            # available it retains the established ordinary-owner path below.
            # Exception: a plural subject pronoun inside a same-sentence
            # causal clause ("threw away 3 apples because they were rotten")
            # may resolve to a unique plural NP in the main clause.
            plural_causal_candidates = None
            if partitive is None and unit.features.get("number") == "plural":
                plural_causal_candidates = _intra_sentence_plural_clause_candidates(
                    reading, unit, reg
                )
                if not plural_causal_candidates:
                    continue
            obligations = unit.obligations()
            for i, ob in enumerate(obligations):
                if ob.need != "refers" or ob.met:
                    continue
                # Form compatibility can rule out a previously linked identity.
                # Recency alone cannot choose among names. A candidate
                # re-mentioned by the current question's LOCAL ASSUMPTION supplies
                # the missing scope boundary: only then does sentence recency become
                # meaningful, and the shared strict-dominance rule still declines a
                # same-sentence tie.
                location_candidates = _prior_location_anaphor_candidates(
                    readings, reading, unit, reg
                )
                actor_candidates = _prior_nonpersonal_actor_candidates(readings, reading, unit, reg)
                continuation_candidates = _indexed_continuation_candidates(readings, reading, unit, reg)
                measured_object_candidates = _measured_object_candidates(readings, reading, reg, unit)
                liability = _liability_candidates(reading, unit, document)
                sale_candidates = _relative_sale_candidates(readings, reading, unit, reg, document)
                measured_actor = False
                dimension = deixis.PERSON
                if plural_causal_candidates:
                    candidates = plural_causal_candidates
                    dimension = deixis.DISCOURSE
                elif partitive is not None:
                    candidates = partitive
                    dimension = deixis.DISCOURSE
                elif liability is not None:
                    candidates = liability
                    dimension = deixis.DISCOURSE
                elif sale_candidates is not None:
                    candidates = sale_candidates
                    dimension = deixis.DISCOURSE
                elif measured_object_candidates is not None:
                    candidates = measured_object_candidates
                    dimension = deixis.DISCOURSE
                elif continuation_candidates is not None:
                    candidates = continuation_candidates
                    dimension = deixis.DISCOURSE
                elif actor_candidates is not None:
                    candidates = actor_candidates
                    dimension = deixis.DISCOURSE
                elif location_candidates is not None:
                    candidates = location_candidates
                    dimension = deixis.PLACE
                else:
                    visible = visible_person_readings(readings, reading)
                    prior_discourse = _discourse_candidates(visible, reading.sentence_index, reg, unit)
                    if reading.question_host is not None:
                        # A postposed condition can refer to names in its host.
                        # They are real mentions, never the syntax probe's stand-ins.
                        host = reading.question_host
                        # Use the same discourse coordinate as the condition,
                        # regardless of the storage order of premise readings.
                        mentions = _discourse_candidates([host], host.sentence_index + 1, reg, unit)
                        prior_discourse.update({key: (reading.sentence_index, target)
                                                for key, (_, target) in mentions.items()})
                    local_subjects = _local_possessive_subject_candidates(
                        reading, unit, reg, readings=readings, discourse=prior_discourse,
                    )
                    # A nested possessor needs the complete identity of its
                    # nominal subject. Retry after the pending owner commits.
                    if any(not key.resolved and target.sense() == "noun"
                           for key, (_, target) in local_subjects.items()):
                        continue
                    prior_owner = _prior_possessive_owner_candidates(
                        visible, reading, unit, reg, local_subjects
                    )
                    if prior_owner is None:
                        continue
                    candidates = local_subjects or prior_owner
                    if not candidates:
                        candidates = prior_discourse
                        candidates.update(_intra_sentence_clause_candidates(reading, unit, reg, prior=candidates))
                        # Measurement can independently license a contextual
                        # subject, but it must never bypass a competing person.
                        if (reg is not None and personal_form(unit, reg)
                                and not any(personal_antecedent(u, reg) for _, u in candidates.values())):
                            measured = _measured_actor_candidates(visible, reading, reg, unit)
                            if measured and (not candidates or measured.keys() == candidates.keys()):
                                candidates = measured
                                measured_actor = True
                    # A named owner may be hidden in a condensed noun, including
                    # when every visible noun candidate explicitly disagrees in
                    # grammatical gender with this pronoun ("Phillip's mother ... he").
                    if (reg is not None and personal_form(unit, reg)
                            and not reg.word_in_category(lemma, "possessive_determiner")
                            and not any(u.sense() == "name" for u in reading.units)):
                        pron_paradigm = getattr(
                            reg.lexicon.get(unit.surface.casefold()), "anaphoric_form", None
                        )
                        all_gender_incompatible = bool(candidates) and pron_paradigm is not None and all(
                            u.sense() == "noun"
                            and (
                                (reg.word_in_category(u.features.get("lemma", u.features["fold"]), "feminine_referent_noun")
                                 and pron_paradigm.paradigm == "third-person-masculine")
                                or (reg.word_in_category(u.features.get("lemma", u.features["fold"]), "masculine_referent_noun")
                                    and pron_paradigm.paradigm == "third-person-feminine")
                            )
                            for _, u in candidates.values()
                        )
                        if not candidates or all_gender_incompatible:
                            possessors = _named_possessor_candidates(visible, reading.sentence_index)
                            if possessors:
                                candidates = possessors
                # Only a declared geographic name used exclusively as a
                # locative object can be removed from personal antecedents.
                # An independent subject mention remains a live competitor.
                if reg is not None and reg.word_in_category(
                    unit.features.get("lemma", unit.features["fold"]), "animate_pronoun"
                ):
                    candidates = {
                        key: candidate for key, candidate in candidates.items()
                        if not _only_geographic_location_mentions(key, readings, reading.sentence_index, reg)
                        and not _only_prenominal_modifier_mentions(key, readings, reading.sentence_index, reg)
                    }
                # A possessive determiner cannot resolve to the head it
                # governs: in "her child", choosing an earlier `child` as
                # the owner would assert self-ownership and, worse, change a
                # repeated explicit owner from `her` to `child`.  The noun
                # attachment recorded by condense gives us this structural
                # exclusion without naming any determiner or kinship word.
                owned_heads = {
                    owned.features.get(
                        "lemma", owned.features.get("fold", "")
                    )
                    for owned in reading.units
                    if owned.features.get("owner_ref_uid") == unit.uid
                }
                if owned_heads:
                    candidates = {
                        lemma: candidate
                        for lemma, candidate in candidates.items()
                        if reference_from_unit(candidate[1]).head not in owned_heads
                    }
                if (owned_heads and not candidates and reg is not None
                        and reg.word_in_category(lemma, "possessive_determiner")):
                    if _anchor_unnamed_possessor(readings, reading, unit):
                        changed.add(reading.sentence_index)
                referents = [
                    deixis.Referent(
                        dimension=dimension,
                        key=(identity if isinstance(identity, ReferenceIdentity)
                             else reference_from_unit(target)).binding_key(),
                        payload=target,
                        sentence=sentence,
                        span=target.span,
                        binding_block=(_binding_block(identity, target, reg)
                                       if dimension == deixis.PERSON and reg is not None
                                       and personal_form(unit, reg) and not measured_actor else None),
                    )
                    for identity, (sentence, target) in candidates.items()
                ]
                assumption_sentences = {
                    candidate.sentence_index
                    for candidate in readings
                    if candidate.assumption
                }
                metric = (
                    deixis.sentence_distance
                    if any(
                        referent.sentence in assumption_sentences
                        for referent in referents
                    )
                    else deixis.constant
                )
                if (dimension == deixis.PERSON and reg is not None
                        and personal_form(unit, reg) and (referents or not
                             reg.unit_in_category(unit, "standalone_possessive_pronoun"))):
                    pending[unit] = Pending(referents, metric, measured_actor)
                    continue
                winner = deixis.resolve(
                    referents,
                    deixis.Origo(sentence=reading.sentence_index, span=unit.span),
                    metric,
                    dimension=dimension,
                    journal=journal,
                    source="bind-discourse",
                )
                if winner is not None:
                    owner_bound |= _commit_reference(reading, unit, winner.payload)
                    changed.add(reading.sentence_index)
                elif (
                    not ob.optional
                    and not candidates
                    and reg is not None
                    and reg.word_in_category(lemma, "standalone_possessive_pronoun")
                    and not reading.text.rstrip().endswith("?")
                ):
                    new = list(obligations)
                    new[i] = Obligation(ob.role, ob.need, target=None, optional=True)
                    reading.record(
                        "bind-standalone-possessive",
                        unit,
                        {"obligations": new},
                        f"{unit.surface!r} is an unanchored standalone possessive in a declarative clause",
                    )
                    changed.add(reading.sentence_index)
        if pending or reflexives:
            before = len(reading.decisions)
            winners = resolve_participants(readings, reading, pending, reflexives, reg, journal)
            if len(reading.decisions) != before:
                changed.add(reading.sentence_index)
            for unit, target in winners.items():
                _commit_reference(reading, unit, target,
                                  reflexive=any(link.dependent is unit for link in reflexives))
                changed.add(reading.sentence_index)
    return changed


def _measure_anaphor_candidate_lemma(unit: Unit) -> str | None:
    if unit.sense() != "noun" or unit.features.get("measure_anaphor"):
        return None
    if unit.features.get("number") != "plural":
        return None
    lemma = unit.features.get("lemma") or unit.features.get("fold")
    return lemma or None


def _bind_measure_anaphor(
    readings: list[Reading], journal: deixis.Journal | None = None
) -> set[int]:
    """Bind unresolved measure-noun anaphors (mining candidate measure-
    noun-anaphor: 'ones'-headed counted NPs, condense.py's merge-measure-
    anaphor) to the UNIQUE prior counted-noun lemma in the document — the
    measure-noun sibling of `_bind_discourse` above, resolving WHAT is
    being counted rather than WHO holds it. Candidates are PLURAL noun-
    sensed units only, drawn from every sentence up to and including this
    one (same-sentence mentions BEFORE the anaphor's own position count
    too — "6 blue balls, ... blue ONES" resolves within one sentence, no
    document round needed for that shape). Zero or two-or-more distinct
    candidate lemmas leaves it unresolved this round (learn.py's `_lemma`
    then returns a reserved sentinel no ask can ever match); a later round
    can still resolve it once a sibling sentence's own anaphor binding
    (rerun_rules) or an unrelated fact narrows the candidate set — the
    same reason `_bind_discourse` re-tries every round instead of once.
    Returns the sentence indexes that gained a binding this round."""
    changed: set[int] = set()
    for reading in readings:
        for unit in reading.units:
            if not unit.features.get("measure_anaphor"):
                continue
            if unit.features.get("antecedent_lemma") is not None:
                continue
            candidates: set[str] = set()
            for other in readings:
                if other.sentence_index > reading.sentence_index:
                    continue
                for cand in other.units:
                    if cand.uid == unit.uid:
                        continue
                    if (
                        other.sentence_index == reading.sentence_index
                        and cand.span[0] >= unit.span[0]
                    ):
                        continue
                    lemma = _measure_anaphor_candidate_lemma(cand)
                    if lemma is not None:
                        candidates.add(lemma)
            # Same primitive, DISCOURSE dimension: this resolves WHAT is counted, not
            # WHO holds it. Typing the candidates is the point — a person antecedent
            # can never be mistaken for a measure-noun antecedent, and vice versa.
            # Constant metric => byte-identical to the `len(candidates) == 1` it
            # replaces. Sorted for a deterministic candidate order (the set's
            # iteration order must never be able to decide a binding).
            winner = deixis.resolve(
                [
                    deixis.Referent(dimension=deixis.DISCOURSE, key=lemma)
                    for lemma in sorted(candidates)
                ],
                deixis.Origo(sentence=reading.sentence_index, span=unit.span),
                deixis.constant,
                dimension=deixis.DISCOURSE,
                journal=journal,
                source="bind-measure-anaphor",
            )
            if winner is not None:
                lemma = winner.key
                reading.record(
                    "bind-measure-anaphor", unit,
                    {"antecedent_lemma": lemma},
                    f"{unit.surface!r} -> {lemma!r} (unique prior counted-noun lemma)",
                )
                changed.add(reading.sentence_index)
    return changed


def run_document(
    premises: list[Reading], reg: Registry, journal: deixis.Journal | None = None,
    *, premise_readings: dict[str, str] | None = None, reference_date=None,
    allowed_origo_roles: frozenset[str] | None = None,
) -> Document:
    log = ArithmeticLog()
    # The journal rides on the log because the log is already threaded everywhere the
    # remaining resolution sites live (every SynthPlugin takes it as its third
    # argument). None whenever tracing is off — bench never builds one.
    log.journal = journal
    doc = Document(readings=premises, store=FactStore(), log=log,
                   premise_readings=dict(premise_readings or {}))

    if reference_date is not None:
        doc.calendar = CalendarFrame(reference_date.weekday(), reference_date, year=reference_date.year,
                                     month=reference_date.month, day=reference_date.day)

    # Only independent, fully matched assertions constrain the common origin.
    # Resolve it before reading any event-relative phrases, irrespective of
    # the order of the calendar assertion and the event in the discourse.
    for reading in premises:
        if reading.assumption or not (assertion := calendar_statement(reading.units, reg)):
            continue
        hits = run_rules(reading, reg, phase="read", log=log, document=doc)
        if any(hit.facts and any(t.calendar_role for t in hit.match.rule.match["sentence"])
               and all(u.uid in hit.match.consumed for u in reading.units if u.sense() != "punct")
               for hit in hits):
            doc.rule_results[reading.sentence_index] = hits
            doc.calendar = add_assertion(doc.calendar, assertion, reading.sentence_index)

    doc.calendar = prepare_calendar(doc, reg)

    def record_matches(reading, results, *, rerun=False):
        """Use the same evidence boundary after resolving a pronoun as on first read."""
        doc.rule_results[reading.sentence_index] = results
        consumed = doc.consumed_uids.setdefault(reading.sentence_index, set())
        # A phrase assertion can describe a transaction without accounting
        # for the price, supplier or existence of an unquantified object.
        # Let the transaction reader check the complete tail independently.
        plain = [u for u in reading.units if u.sense() not in {"article", "punct", "quantifier"}]
        affirmative = (
            len(plain) >= 3 and plain[1].sense() == "verb" and bool(results)
            and all(hit.facts and all(
                isinstance(f, (Atom, VerbalRelation)) and f.polarity
                and not (f.provenance.modal or f.provenance.group_scope or f.provenance.class_reading)
                for f in hit.facts) for hit in results)
            and not any(u.features.get("value_kind") for u in plain)
        )
        for verb in plain:
            if verb.sense() == "verb" and bool(verb.features.get("phrase_description")) != affirmative:
                reading.record("phrase-description", verb, {"phrase_description": affirmative},
                               "check independent arguments of an affirmative predicate")
        # Rebuild on every rematch. No role survives the loss of its construction.
        roles = {}
        for hit in results:
            for predicate, participants in hit.match.rule.event_roles.items():
                verb = hit.match.slots.get(predicate)
                if not hit.facts or verb is None:
                    continue
                for role, name in participants.items():
                    if (unit := hit.match.slots.get(name)) is not None:
                        roles.setdefault(unit, {})[role, verb.uid] = None
        for unit in reading.units:
            current = tuple(roles.get(unit, ()))
            if unit.features.get("event_roles", ()) != current:
                reading.record("event-roles", unit, {"event_roles": current},
                               "roles in the matched predicate and comparison")
        structured = {uid for hit in results if not hit.match.phrase_assertion()
                      for uid in hit.match.consumed}
        for r in results:
            _satisfy_pattern_obligations(reading, r, reg, journal)
            if reading.operand_span and r.match.rule.overlapping and r.match.rule.match["sentence"][0].syntax:
                # The typed view may coexist with a lexical fact. It must
                # not mask that fact's ordinary observation or provenance.
                continue
            for uid in r.match.consumed:
                unit = reading.unit(uid)
                opaque = uid not in structured
                if rerun and uid in consumed and bool(unit.features.get("phrase_only")) == opaque:
                    continue
                consumed.add(uid)
                change = {"pattern_consumed": True}
                if opaque or unit.features.get("phrase_only"):
                    change["phrase_only"] = opaque
                reading.record(
                    "pattern-consume", unit, change,
                    f"consumed by rule {r.match.rule.id}",
                    rule_id=r.match.rule.id,
                )

    # Round zero precedes discourse binding.
    for reading in premises:
        reading.calendar = doc.calendar
        results = doc.rule_results.get(reading.sentence_index)
        if results is None:
            results = run_rules(reading, reg, phase="read", log=log, document=doc)
        record_matches(reading, results)

    def rebuild_store() -> FactStore:
        store = FactStore(references=tuple({
            reference_from_unit(unit)
            for reading in premises for unit in reading.units
            if unit.sense() in ("name", "noun")
            and not unit.features.get("class_location") and not unit.features.get("local_binder")
            and is_referential_entity(reading, unit, reg,
                                      bare_reference_category="bare_entity_reference")
        }))
        from .comparison_scope import bind_comparison_heads, scope_observations
        comparisons = any(isinstance(f, Relation) for results in doc.rule_results.values()
                          for hit in results for f in hit.facts)
        for reading in premises:
            observations = learn(reading, reg)
            bind_observations(observations, premises, reading, store, reg, journal)
            if comparisons:
                scope_observations(observations, reading, reg)
            store.admit_sentence(doc.rule_results.get(reading.sentence_index, []), observations, reg)
        if comparisons:
            bind_comparison_heads(store, premises)
        from .resource_accounting import compose_resource_accounts

        compose_resource_accounts(store, premises, reg)
        event_times = sorted(
            store.by_kind(EventTime),
            key=lambda fact: (fact.offset, fact.event),
        )
        for index, earlier in enumerate(event_times):
            for later in event_times[index + 1 :]:
                if earlier.offset >= later.offset:
                    continue
                store.admit(
                    Before(
                        provenance=Provenance(
                            source="inference/temporal-order",
                            sentence=later.provenance.sentence,
                        ),
                        earlier=earlier.event,
                        later=later.event,
                    )
                )
        for constraint in store.by_kind(LocationConstraint):
            if (
                constraint.modality != "impossible"
                or constraint.transition != "terminates"
            ):
                continue
            for event in store.by_kind(LocationEvent):
                if event.effect != "terminates" or event.place != constraint.place:
                    continue
                store.admit(
                    LocationConstraintViolation(
                        provenance=Provenance(
                            source="inference/location-constraint-conflict",
                            sentence=event.provenance.sentence,
                            assumption=constraint.provenance.assumption,
                        ),
                        event=event.event,
                        entity=event.entity,
                        place=event.place,
                        transition=event.effect,
                    )
                )
        from .item_references import bind_item_classes
        bind_item_classes(store, premises, reg, log)
        from .collection_extent import CollectionField, project_selections
        log.collections = CollectionField(premises, doc.premise_readings)
        log.collections.observe(store, reg)
        project_selections(store, reg, log)
        saturate(store, reg, log)
        log.collections.partitions(store)
        return store

    def rerun_rules(sentence_indexes: set[int]) -> None:
        """Discourse binding changed these sentences — their pattern rules
        get a fresh look (a resolved pronoun now satisfies name slots)."""
        for reading in premises:
            if reading.sentence_index not in sentence_indexes:
                continue
            results = run_rules(reading, reg, phase="read", log=log, document=doc)
            record_matches(reading, results, rerun=True)

    doc.store = rebuild_store()
    for round_no in range(1, MAX_ROUNDS + 1):
        doc.rounds = round_no
        if journal is not None:
            journal.round = round_no
        # A payment may match only after the payer is bound. Give it
        # one pass to identify the debt before ordinary fallback. Other
        # object links must remain available to their own constructions.
        deferred = tuple(
            u for r in premises
            if round_no == 1 and any(
                v.sense() == "pronoun" and personal_form(v, reg) for v in r.units
            ) and any(v.features.get("liability_reference")
                      or reg.unit_in_category(v, "payment_verb") for v in r.units)
            for u in r.units if u.sense() == "pronoun"
            and reg.unit_in_category(u, "singular_inanimate_pronoun")
        )
        # Allow selection rules to match once their subject resolves.
        # Unclaimed objects go back to ordinary discourse on the next pass.
        if round_no == 1:
            deferred += tuple(
                u for r in premises
                if any(reg.unit_in_category(v, "quantity_event_verb") for v in r.units)
                and any(v.sense() == "pronoun" and personal_form(v, reg) for v in r.units)
                for i, u in enumerate(r.units) if i > 0 and reg.unit_in_category(u, "pool_pronoun")
                and (reg.unit_in_category(r.units[i - 1], "partitive")
                     or i + 1 < len(r.units) and reg.unit_in_category(r.units[i + 1], "collection_total_marker"))
            )
        changed = _bind_discourse(
            premises,
            structural_pronouns=deferred,
            journal=journal,
            reg=reg,
            document=doc,
            allowed_origo_roles=allowed_origo_roles,
        )
        if deferred and not changed:
            changed = _bind_discourse(
                premises, journal=journal, reg=reg, document=doc, only_pronouns=deferred,
                allowed_origo_roles=allowed_origo_roles,
            )
        changed |= _bind_measure_anaphor(premises, journal=journal)
        if not changed:
            break
        rerun_rules(changed)
        doc.store = rebuild_store()
    else:
        raise RuntimeError(
            f"document loop did not settle in {MAX_ROUNDS} rounds — "
            "a synthesizer or discourse pass is oscillating"
        )

    if doc.premise_readings and doc.premise_readings.keys() - doc.reading_choices.keys():
        raise ValueError("unknown or stale premise reading")
    doc.gaps = collect_gaps(premises)
    return doc
