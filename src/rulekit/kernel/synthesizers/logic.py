"""Logic, alias, sortal, class-refinement, and quantified-quantity synthesizers."""

from __future__ import annotations

import itertools
from dataclasses import dataclass, replace

from ...data.registry import Registry
from .. import deixis
from ..evaluate import ArithmeticLog, EvaluationError, evaluate
from ..facts import FactStore
from ..measures import _resolve_measure, _resolve_measure_against
from ..model import (
    Alias,
    AnchorQuantity,
    Atom,
    BoundedActivityInquiry,
    ClassRefinement,
    CollectionContext,
    Conditional,
    ContainerContent,
    Disjunction,
    EnumeratedDisjunction,
    Fact,
    Goal,
    GroupTotal,
    MeasuredContentChange,
    Membership,
    PartitionAggregateShare,
    PartitionQuantity,
    Predication,
    Price,
    Provenance,
    Quantified,
    QuantifiedAdjustment,
    QuantifiedQuantity,
    Quantity,
    Relation,
    TotalityEvent,
    TotalityTransfer,
    VerbalRelation,
)
from ..reference_identity import (
    ReferenceIdentity,
    reference_pool,
    resolve_reference,
    scope_reference_store,
)
from ..temporal import normalize_perspective, perspectives_match
from ..totals import _entity_total, _sign

def _enumeration_elimination_synth(
    store: FactStore, reg: Registry, log: ArithmeticLog
) -> list[Fact]:
    """Stage 9h: n-way disjunctive elimination over an exhaustive counted
    enumeration. EnumeratedDisjunction(cls, options) says every member of
    cls is SOME option (inclusive — patterns.py minted it only because the
    stated count matched the list). For a stated member of cls with all
    options but exactly one REFUTED by explicit negative atoms, the last
    option holds.

    Soundness guards, each load-bearing:
    - the entity must be a POSITIVE stated member of cls (no membership,
      no elimination — the Joey null control);
    - a member with any POSITIVE option atom is already decided — emit
      nothing (dedup would eat a duplicate anyway; a DIFFERENT positive
      option is consistent under the inclusive reading, so asserting the
      last undecided one from it would be unsound);
    - every non-final option must be refuted by an explicit negative atom
      — exactly one option may lack an atom entirely;
    - a QUARANTINED atom on (entity, option) means contradictory premises
      touched the disjunction: the pair vanishes from store.facts, so the
      option would otherwise read as merely "undecided" and the
      elimination would assert from a contradiction. Skip the entity.
    """
    enums = [f for f in store.facts if isinstance(f, EnumeratedDisjunction)]
    if not enums:
        return []
    out: list[Fact] = []
    polarity: dict[tuple[str, str, str | None], bool] = {}
    members: dict[str, list[Atom]] = {}
    for f in store.facts:
        if isinstance(f, Atom):
            polarity[(f.entity, f.pred, f.provenance.temporal_perspective)] = f.polarity
            if f.polarity:
                members.setdefault(f.pred, []).append(f)
    tainted = {
        (f.entity, f.pred) for f in store.quarantined if isinstance(f, Atom)
    }
    for enum in enums:
        for member in members.get(enum.cls, ()):
            entity = member.entity
            period = member.provenance.temporal_perspective
            if any((entity, o) in tainted for o in enum.options):
                continue
            decided = [polarity.get((entity, o, period)) for o in enum.options]
            if any(p is True for p in decided):
                continue  # already classified — nothing to eliminate toward
            open_opts = [
                o for o, p in zip(enum.options, decided) if p is None
            ]
            # exactly one open AND every other option explicitly refuted —
            # redundant given the positive-atom skip above, but the
            # conjunction is the statement of the inference and must
            # survive any future edit to that skip
            if len(open_opts) != 1:
                continue
            if sum(1 for p in decided if p is False) != len(enum.options) - 1:
                continue
            out.append(Atom(
                provenance=Provenance(
                    source="synth/enumeration-elimination", sentence=-1,
                    temporal_perspective=period, assumption=member.provenance.assumption,
                ),
                entity=entity, pred=open_opts[0], polarity=True,
                indef_obj=True,
            ))
    return out


def _name_prefix_alias_synth(
    store: FactStore, reg: Registry, log: ArithmeticLog
) -> list[Fact]:
    """Stage 9j: name-shortening identity — a story that says "Islip
    Speedway is …" and then "Islip is …" is using one name twice, and the
    9e alias-copy synths carry every ground atom across once the Alias
    exists. This is the INFERENCE the 9e reader deliberately excluded
    (model.Alias's docstring drew the boundary), built as its own gated
    mechanism:

    - both names must already be FACT SUBJECTS in the story (an entity
      mentioned only in the question never aliases — no premise uses the
      short form, so nothing licenses the identification);
    - the short name's words must be a strict word-PREFIX of the long
      name's;
    - the long extension must be UNIQUE for the short form: with 'John
      Smith' and 'John Jones' both present, 'John' identifies neither.
    """
    subjects = {
        f.entity
        for f in store.facts
        if isinstance(f, (Atom, Disjunction))
    }
    out: list[Fact] = []
    have = {(f.a, f.b) for f in store.facts if isinstance(f, Alias)}
    for short in subjects:
        sw = short.split()
        longs = [
            e for e in subjects
            if e != short and len(e.split()) > len(sw) and e.split()[: len(sw)] == sw
        ]
        if len(longs) == 1 and (short, longs[0]) not in have:
            out.append(Alias(
                provenance=Provenance(source="synth/name-prefix-alias", sentence=-1),
                a=short, b=longs[0],
            ))
    return out


def _name_head_sortal_synth(
    store: FactStore, reg: Registry, log: ArithmeticLog
) -> list[Fact]:
    """Stage 9j: the head-noun sortal — a multi-word proper name whose
    FINAL word names a class the story actively quantifies over carries
    that class as its sort: 'Islip Speedway' is a speedway exactly when
    some universal/conditional in the story ranges over 'speedway'.

    The join-driven gate is the soundness argument: a free-floating
    "every name asserts its head" rule is wrong ('The Salmon of Doubt'
    is not a salmon of anything), so the sortal minted here must (a)
    come from a ≥2-word entity, (b) contain no partitive word (the
    titular-name shapes stay out), and (c) have its head ALREADY be a
    quantified class in this story — the story itself must treat the
    head as a sort before a name is read as declaring it."""
    classes = {
        f.cls
        for f in store.facts
        if isinstance(f, (Quantified, Conditional))
    }
    if not classes:
        return []
    out: list[Fact] = []
    ents = {f.entity for f in store.facts if isinstance(f, Atom)}
    decided = {(f.entity, f.pred) for f in store.facts if isinstance(f, Atom)}
    for e in ents:
        words = e.split()
        if len(words) < 2:
            continue
        if any(reg.word_in_category(w, "partitive") for w in words):
            continue
        head = words[-1]
        if head in classes and (e, head) not in decided:
            out.append(Atom(
                provenance=Provenance(source="synth/name-head-sortal", sentence=-1),
                entity=e, pred=head, polarity=True,
            ))
    return out


def _subject_role_derivation_synth(
    store: FactStore, reg: Registry, log: ArithmeticLog
) -> list[Fact]:
    """Derive an exact nominal role from one declared verbal/PP relation.

    The registry table owns every lexical decision: verb lemma, role noun,
    and which preposition may survive in the role phrase. The kernel only
    joins that frozen mapping to a positive structured relation and preserves
    its complete PP object. No mapping means no inference.
    """

    out: list[Fact] = []
    for relation in store.by_kind(VerbalRelation):
        if not relation.polarity or not relation.prep or not relation.obj:
            continue
        role = reg.subject_role_derivations.get(
            (relation.verb, relation.prep)
        )
        if role is None:
            continue
        out.append(Atom(
            provenance=Provenance(
                source="synth/subject-role-derivation",
                sentence=-1,
                assumption=relation.provenance.assumption,
                temporal_perspective=relation.provenance.temporal_perspective,
            ),
            entity=relation.entity,
            pred=f"{role} {relation.prep} {relation.obj}",
            polarity=True,
        ))
    return out


def _declared_refinement(phrase: str, reg: Registry) -> str | None:
    """Return the exact superclass licensed by one leading modifier.

    The category owns the lexical decision.  This helper only removes one
    canonical leading token and preserves the complete remainder, including
    PP restrictions.  Undeclared, multiword, or empty shapes fail closed.
    """

    modifier, separator, superclass = phrase.partition(" ")
    if (
        not separator
        or not superclass
        or not reg.word_in_category(modifier, "refining_modifier")
    ):
        return None
    return superclass


def _class_refinement_synth(
    store: FactStore, reg: Registry, log: ArithmeticLog
) -> list[Fact]:
    """Materialize declared class refinement without intersective leakage."""

    out: list[Fact] = []
    candidates: list[tuple[Fact, str]] = []
    candidates.extend(
        (fact, fact.collection)
        for fact in store.by_kind(Membership)
        if fact.polarity
    )
    candidates.extend(
        (fact, fact.pred)
        for fact in store.by_kind(Atom)
        if fact.polarity and isinstance(fact.pred, str)
    )
    candidates.extend(
        (fact, fact.cls)
        for fact in store.by_kind(QuantifiedQuantity)
    )
    candidates.extend(
        (fact, fact.cls)
        for fact in store.by_kind(QuantifiedAdjustment)
    )

    for fact, subclass in candidates:
        superclass = _declared_refinement(subclass, reg)
        if superclass is None:
            continue
        provenance = Provenance(
            source="synth/declared-class-refinement",
            sentence=fact.provenance.sentence,
            assumption=fact.provenance.assumption,
            temporal_perspective=fact.provenance.temporal_perspective,
        )
        out.append(ClassRefinement(
            provenance=provenance,
            subclass=subclass,
            superclass=superclass,
        ))
        if isinstance(fact, Membership):
            out.append(Membership(
                provenance=provenance,
                member=fact.member,
                collection=superclass,
                polarity=True,
            ))
        elif isinstance(fact, Atom):
            out.append(Atom(
                provenance=provenance,
                entity=fact.entity,
                pred=superclass,
                polarity=True,
                indef_obj=fact.indef_obj,
            ))
        # A class-wide quantity over the subclass must never widen to the
        # superclass.  Its only output here is the explicit ontology edge.
    return out


def _class_scope_compatible(
    superclass: str, base_class: str, reg: Registry
) -> bool:
    """Whether one base class is a compatible scoped form of a superclass.

    Exact class keys always compose.  A base may additionally preserve a
    prepositional restriction (``teacher at university`` for superclass
    ``teacher``), but only when the first extra token is declared as a
    preposition.  This is phrase structure, not a word list, and it fails
    closed for arbitrary shared-prefix classes.
    """

    if base_class == superclass:
        return True
    prefix = f"{superclass} "
    if not base_class.startswith(prefix):
        return False
    first_extra = base_class[len(prefix):].partition(" ")[0]
    return bool(first_extra) and reg.word_in_category(
        first_extra, "preposition"
    )


def _quantified_quantity_materialization_synth(
    store: FactStore, reg: Registry, log: ArithmeticLog
) -> list[Fact]:
    """Materialize exact class quantities and unique additive refinements.

    The ordinary base and adjusted cases intentionally share this plugin. If
    separate monotone rules first emitted the inherited baseline and later
    emitted the adjusted value, the store would correctly quarantine them as
    contradictory state quantities. Here an applicable adjustment suppresses
    its compatible baseline and emits exactly one final value, while zero or
    multiple compatible baselines emit none and are caught by the unresolved
    derivation guard before any numeric answer can commit.
    """

    # One exact positive class-membership witness per (entity, class). Prefer
    # Atom when both representations exist so the old PP-instantiation
    # provenance remains stable; simple copular membership takes the sibling
    # source below.
    from ..temporal import PRESENT, TIMELESS
    memberships: dict[tuple[str, str], Fact] = {}
    for fact in store.by_kind(Atom):
        if (fact.polarity and not fact.provenance.modal
                and fact.provenance.temporal_perspective in (None, PRESENT, TIMELESS)):
            memberships.setdefault((fact.entity, fact.pred), fact)
    for fact in store.by_kind(Membership):
        if fact.polarity:
            memberships.setdefault((fact.member, fact.collection), fact)

    bases = list(store.by_kind(QuantifiedQuantity))
    adjustments = list(store.by_kind(QuantifiedAdjustment))
    refinements: dict[str, list[ClassRefinement]] = {}
    for refinement in store.by_kind(ClassRefinement):
        refinements.setdefault(refinement.subclass, []).append(refinement)

    # Every exact (member, universal) pair is a potential ordinary base
    # materialization. A compatible active adjustment marks the pair as
    # suppressed even when the complete resolution later proves ambiguous.
    base_applications: list[tuple[str, QuantifiedQuantity, Fact]] = []
    entities = sorted({entity for entity, _class in memberships})
    for entity in entities:
        for base in bases:
            evidence = memberships.get((entity, base.cls))
            if evidence is not None:
                base_applications.append((entity, base, evidence))

    # Group active adjustments by the state quantity they would determine.
    # Multiple distinct adjustment classes for one entity/measure are not
    # ordered; the group stays unresolved.
    grouped: dict[
        tuple[str, str, str],
        list[
            tuple[
                QuantifiedAdjustment,
                Fact,
                tuple[QuantifiedQuantity, ...],
            ]
        ],
    ] = {}
    suppressed: set[tuple[str, QuantifiedQuantity]] = set()
    for entity in entities:
        for adjustment in adjustments:
            membership_evidence = memberships.get((entity, adjustment.cls))
            if membership_evidence is None:
                continue
            compatible: list[QuantifiedQuantity] = []
            for base in bases:
                if (
                    base.measure != adjustment.measure
                    or base.verb != adjustment.verb
                    or (entity, base.cls) not in memberships
                ):
                    continue
                if any(
                    _class_scope_compatible(
                        refinement.superclass, base.cls, reg
                    )
                    for refinement in refinements.get(adjustment.cls, ())
                ):
                    compatible.append(base)
                    suppressed.add((entity, base))
            grouped.setdefault(
                (entity, adjustment.measure, adjustment.verb), []
            ).append((adjustment, membership_evidence, tuple(compatible)))

    out: list[Fact] = []
    for entity, base, evidence in base_applications:
        if (entity, base) in suppressed:
            continue
        source = (
            "synth/quantified-quantity-instantiation"
            if isinstance(evidence, Atom)
            else "synth/quantified-quantity-membership-instantiation"
        )
        quantity = Quantity(
            provenance=Provenance(
                source=source,
                sentence=-1,
                assumption=(
                    base.provenance.assumption
                    or evidence.provenance.assumption
                ),
            ),
            entity=entity,
            measure=base.measure,
            value=base.value,
            verb=base.verb,
        )
        if quantity.key() not in {collision.key for collision in store.collisions}:
            out.append(quantity)

    existing_adjusted = {
        quantity.key()
        for quantity in store.by_kind(Quantity)
        if quantity.provenance.source.startswith(
            "synth/quantified-adjustment-materialization"
        )
    }
    existing_adjusted.update(
        ambiguity.key
        for ambiguity in store.agreement_ambiguities
        if ambiguity.retained.source.startswith(
            "synth/quantified-adjustment-materialization"
        )
        or ambiguity.deduped.source.startswith(
            "synth/quantified-adjustment-materialization"
        )
    )
    collision_keys = {collision.key for collision in store.collisions}
    for (entity, measure, verb), resolutions in sorted(grouped.items()):
        if len(resolutions) != 1:
            continue
        adjustment, membership_evidence, compatible = resolutions[0]
        if len(compatible) != 1:
            continue
        base = compatible[0]
        quantity_key = ("quantity", entity, measure, verb, None, None)
        if quantity_key in existing_adjusted or quantity_key in collision_keys:
            continue
        proof_source = (
            "synth/quantified-adjustment-materialization"
            f"[base={base.provenance.source};"
            f"adjustment={adjustment.provenance.source}"
            + (
                f";assumption={membership_evidence.provenance.source}"
                f"@{membership_evidence.provenance.sentence}"
                if membership_evidence.provenance.assumption
                else ""
            )
            + "]"
        )
        try:
            value = evaluate(
                "base + adjustment",
                {"base": base.value, "adjustment": adjustment.offset},
                log,
                source=proof_source,
            )
        except EvaluationError:
            continue
        if value < 0:
            continue
        out.append(Quantity(
            provenance=Provenance(
                source=proof_source,
                sentence=adjustment.provenance.sentence,
                assumption=(
                    base.provenance.assumption
                    or adjustment.provenance.assumption
                    or membership_evidence.provenance.assumption
                ),
            ),
            entity=entity,
            measure=measure,
            value=value,
            verb=verb,
        ))
    return out
