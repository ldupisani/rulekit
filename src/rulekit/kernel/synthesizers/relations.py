"""Relation, anchor, goal, and sum-constraint saturation synthesizers."""

from __future__ import annotations

from dataclasses import replace

from ...data.registry import Registry
from .. import deixis
from ..comparison_scope import compatible_evidence, derived_fields
from ..evaluate import ArithmeticLog, evaluate
from ..facts import FactStore
from ..joint_totals import whole_shares_required
from ..measures import _resolve_measure_against
from ..temporal import PRESENT, logic_perspective
from ..model import (
    AnchorQuantity,
    Fact,
    Goal,
    GroupClaim,
    GroupTotal,
    Predication,
    Price,
    Provenance,
    Quantity,
    Rate,
    Relation,
)
from ..reference_identity import (
    ReferenceIdentity,
    reference_pool,
    resolve_reference,
)
from ..temporal import normalize_perspective, perspectives_match
from ..totals import _entity_total

# mining candidate anaphoric-multiplier-standards: reserved `Relation.standard`
# sentinels for a DEMONSTRATIVE standard ("twice that much/many/amount/number",
# "3 times that price") — never a real entity lemma (both contain characters
# no tokenizer-produced lemma can), so they can never collide with a genuine
# document entity. Two, not one, so the quantity-anchored and price-anchored
# resolution paths in `_relations_synth` stay structurally disjoint.
_ANAPHOR_QUANTITY_STANDARD = "$anaphor:quantity$"
_ANAPHOR_PRICE_STANDARD = "$anaphor:price$"

# mining candidate elided-comparative-standards: a THIRD reserved sentinel,
# for a comparative whose standard is ELIDED ENTIRELY — no "as Y"/"than Y"
# clause at all ("Boy A holds 7 fish. Boy B has three times as many fish in
# his aquarium.") — never a real entity lemma either, same `$...$` shape as
# the two anaphor sentinels above, so it can never collide with one of them
# or with a genuine document entity. Deliberately its OWN sentinel, not one
# of the two anaphor ones: an anaphor sentinel's standard is a DEMONSTRATIVE
# ("that much") naming no entity AND no measure noun either (the pattern
# rule never states one), so it resolves against the unique prior fact of
# the right KIND document-wide. This sentinel normally carries a real,
# stated `measure` and resolves against the unique OTHER entity already
# holding that SAME measure. The fully elided additive sibling also leaves
# `measure` null; that narrower shape resolves both omissions from the
# unique prior Quantity belonging to another entity.
_ELIDED_STANDARD = "$elided:standard$"

# A goal-relative holding ("half the money she needs") names no independent
# comparison entity. The subject's unique compatible Goal is its standard.
_GOAL_STANDARD = "$goal:subject$"


def _verb_key(verb: str, reg: Registry) -> str:
    # ALL state verbs describe the same holding ("owns 15x as many" +
    # "has 300" must not derive two Loris) — they share one key
    if verb in ("have", "be") or reg.word_in_category(verb, "state"):
        return "have"
    return verb


def _goal_relation_synth(
    store: FactStore, reg: Registry, log: ArithmeticLog
) -> list[Fact]:
    """Resolve goal-scoped comparisons against other stated goals.

    A relation headed by a declared ``goal_predicate`` describes target
    quantities, not actual holdings.  It therefore anchors only on the
    standard entity's unique compatible Goal and emits another Goal.  The
    ordinary affine synthesizer explicitly ignores the same relation so a
    current Quantity can never be mistaken for somebody else's target.
    """

    out: list[Fact] = []
    for relation in store.by_kind(Relation):
        if (
            relation.measure is None
            or relation.standard == _GOAL_STANDARD
            or not reg.word_in_category(relation.verb, "goal_predicate")
        ):
            continue
        period = logic_perspective(relation.provenance.temporal_perspective, reg)
        if relation.provenance.modal or (relation.provenance.temporal_perspective and not period):
            continue
        goals = [
            goal
            for goal in store.by_kind(Goal)
            if not goal.is_direct_preference(reg)
            and goal.entity == relation.standard and not goal.provenance.modal
            and (not period or logic_perspective(goal.provenance.temporal_perspective, reg) == period)
            and _resolve_measure_against(
                relation.measure,
                {goal.measure},
                reg,
                journal=log.journal,
            )
            == goal.measure
        ]
        if len(goals) != 1:
            continue
        standard = goals[0]
        value = evaluate(
            f"{relation.factor} * {standard.value} + {relation.offset}",
            {},
            log,
            source=f"goal-relation:{relation.provenance.source}",
        )
        if value < 0:
            continue
        derived = Goal(
            provenance=Provenance(
                source="synth/goal-relation",
                sentence=relation.provenance.sentence,
                temporal_perspective=period,
                assumption=relation.provenance.assumption or standard.provenance.assumption,
            ),
            entity=relation.subject,
            measure=standard.measure,
            value=value,
            verb=relation.verb,
            target=standard.target,
        )
        log.record_derivation(derived, (relation, standard), "synth/goal-relation")
        out.append(derived)
    return out


def _goal_progress_synth(
    store: FactStore, reg: Registry, log: ArithmeticLog
) -> list[Fact]:
    """Materialize current holdings stated as a fraction of a known goal."""

    out: list[Fact] = []
    for relation in store.by_kind(Relation):
        if relation.standard != _GOAL_STANDARD or relation.measure is None:
            continue
        goals = [
            goal
            for goal in store.by_kind(Goal)
            if not goal.is_direct_preference(reg)
            and goal.entity == relation.subject
            and (not goal.provenance.temporal_perspective
                 or logic_perspective(goal.provenance.temporal_perspective, reg) == PRESENT)
            and _resolve_measure_against(
                relation.measure,
                {goal.measure},
                reg,
                journal=log.journal,
            )
            == goal.measure
        ]
        if len(goals) != 1:
            continue
        goal = goals[0]
        if any(
            quantity.entity == relation.subject
            and quantity.measure == goal.measure
            and quantity.is_state
            for quantity in store.by_kind(Quantity)
        ):
            continue
        value = evaluate(
            f"{relation.factor} * {goal.value} + {relation.offset}",
            {},
            log,
            source=f"goal-progress:{relation.provenance.source}",
        )
        out.append(
            Quantity(
                provenance=Provenance(
                    source="synth/goal-progress",
                    sentence=relation.provenance.sentence,
                ),
                entity=relation.subject,
                measure=goal.measure,
                value=value,
                verb=relation.verb,
            )
        )
    return out


def _relations_synth(store: FactStore, reg: Registry, log: ArithmeticLog) -> list[Fact]:
    """Resolve Relation facts against known Quantities:
    subject = factor*standard + offset, hop by hop (raw factors visible)."""

    out: list[Fact] = []

    def relation_provenance(rel: Relation, anchor: Quantity, *, inverse=False) -> Provenance:
        scope = rel.provenance.standard_scope if inverse else rel.provenance.scope
        if inverse and scope and scope.role == "inventory" and scope == rel.provenance.scope:
            scope = None  # No site was asserted for the standard.
        event = rel.provenance.attribution
        return Provenance(
            source="synth/relation",
            scope=scope,
            attribution=replace(event, site=scope.site, site_preposition=scope.marker)
            if scope and event else None,
            sentence=rel.provenance.sentence,
            temporal_perspective=rel.provenance.temporal_perspective,
            assumption=rel.provenance.assumption or anchor.provenance.assumption,
        )

    def compatible_anchor(rel: Relation, known: Quantity) -> bool:
        required = normalize_perspective(
            rel.provenance.temporal_perspective, reg
        )
        if required is None:
            # A finite predicate on a count comparison must agree with
            # independently dated evidence, including repeated predicates.
            stated = logic_perspective(rel.provenance.temporal_perspective, reg)
            if not stated:
                return True
            head = known.provenance.temporal_perspective or store.comparison_heads.get(
                (known.provenance, known.verb))
            observed = logic_perspective(head, reg)
            return not observed or observed == stated
        return perspectives_match(
            required, known.provenance.temporal_perspective, reg
        )
    # a relation anchors on ANY known quantity of the standard, but only an
    # existing STATE for the subject blocks resolution — the subject's own
    # EVENTS ("John lost 3") accumulate on top of the derived state
    def verb_key(verb: str) -> str:
        return _verb_key(verb, reg)

    quantities: dict[tuple[str, str], Quantity] = {}
    by_verb: set[tuple[str, str, str]] = set()
    # Owner-qualified mirrors of the bare indexes. Quantity keeps its bare
    # entity lemma for compatibility, while `owner` records which possessed
    # instance it denotes. A relation carrying an owner must use this exact
    # index and may never borrow another owner's same-headed noun.
    owned_quantities: dict[tuple[str, str, str], Quantity] = {}
    by_verb_owned: set[tuple[str, str, str, str]] = set()
    # mining candidate labeled-entity-relations: a SECOND, label-keyed index
    # beside the bare-entity ones above — read ONLY when a relation's own
    # `subject_label`/`standard_label` is set (Relation, model.py), never
    # consulted for an ordinary unlabeled relation, so every existing
    # relation's resolution path below is untouched byte-for-byte. Keyed on
    # the entity's BARE lemma (stripped of any `[label]` suffix
    # facts.py's collision-time re-key may already have applied) so a
    # lookup succeeds whether or not the target quantity has collided with
    # a same-lemma sibling yet — `q.label` itself survives that re-key
    # unchanged (facts.py's `replace()` only ever touches `entity`).
    labeled_quantities: dict[tuple[str, str, str], Quantity] = {}
    by_verb_labeled: set[tuple[str, str, str, str]] = set()
    # mining candidate qualified-measure-keys: a THIRD, qualifier-keyed
    # index beside the bare-entity and label ones above — read ONLY when a
    # relation's own `measure_qualifier`/`standard_qualifier` is set, never
    # consulted for an ordinary unqualified relation, so every existing
    # relation's resolution path stays untouched byte-for-byte. Keyed on
    # the entity and the measure's BARE lemma (stripped of any
    # `[qualifier]` suffix facts.py's collision-time re-key may already
    # have applied — the SAME base-lemma stripping `labeled_quantities`
    # above uses for `entity`, one field over for `measure`), so a lookup
    # succeeds whether or not the target quantity has collided with a
    # same-lemma sibling yet.
    qualified_quantities: dict[tuple[str, str, str], Quantity] = {}
    by_verb_qualified: set[tuple[str, str, str, str]] = set()
    # mining candidate qualified-measure-keys: which (entity, base measure)
    # pairs ALREADY have a collision-split `measure[qualifier]` sibling in
    # the store, read by the same-holder subtype branches below to decide
    # whether a NEWLY derived sibling must be emitted PRE-bracketed. A 3+
    # way qualified chain ("12 pink pens" -> derive green -> derive blue")
    # only ever pairwise-collides ONCE: once pink/green have already split
    # to 'pen[pink]'/'pen[green]', a THIRD bare-'pen' fact for blue no
    # longer shares either sibling's key at all and would never collide
    # (and so never split) via facts.py's ordinary same-key admission path
    # — it would silently sit alongside them as an orphan bare-keyed
    # holding, and the fold would answer from ONE sibling instead of all
    # three. Emitting the THIRD-plus sibling already bracketed sidesteps
    # this: it lands with its own distinct key from the start, alongside
    # its already-split siblings, with nothing left to collide over.
    already_split_bases: set[tuple[str, str]] = set()
    for q in store.by_kind(Quantity):
        quantities.setdefault((q.entity, q.measure), q)
        by_verb.add((q.entity, q.measure, verb_key(q.verb)))
        if q.is_state:
            quantities[(q.entity, q.measure)] = q
        if q.owner:
            base_entity = q.entity.split("[", 1)[0]
            owned_quantities.setdefault(
                (base_entity, q.owner, q.measure), q
            )
            by_verb_owned.add(
                (base_entity, q.owner, q.measure, verb_key(q.verb))
            )
            if q.is_state:
                owned_quantities[
                    (base_entity, q.owner, q.measure)
                ] = q
        if q.label:
            base = q.entity.split("[", 1)[0]
            labeled_quantities.setdefault((base, q.measure, q.label), q)
            by_verb_labeled.add((base, q.measure, verb_key(q.verb), q.label))
            if q.is_state:
                labeled_quantities[(base, q.measure, q.label)] = q
        if q.measure_qualifier:
            base_measure = q.measure.split("[", 1)[0]
            qualified_quantities.setdefault((q.entity, base_measure, q.measure_qualifier), q)
            by_verb_qualified.add(
                (q.entity, base_measure, verb_key(q.verb), q.measure_qualifier)
            )
            if q.is_state:
                qualified_quantities[(q.entity, base_measure, q.measure_qualifier)] = q
        if "[" in q.measure:
            already_split_bases.add((q.entity, q.measure.split("[", 1)[0]))

    pool = reference_pool(store)

    def participant_quantities(reference):
        identity = resolve_reference(reference, pool)
        if identity is None:
            return []
        return [q for q in store.by_kind(Quantity)
                if resolve_reference(q.entity_ref, pool) == identity]

    def qualified_lookup(entity, measure, measure_qualifier):
        from ..totals import _subtype_quantity
        return _subtype_quantity(store, reg, rel, measure, measure_qualifier, log)

    def anchor_measure(entity, measure, label=None, owner=None, *, reference):
        from ..totals import _relation_item_evidence
        projection = _relation_item_evidence(store, rel, reference, measure, reg, log)
        if projection is None:
            return None
        scoped, candidates, resolved_measure = projection
        if (any(q.provenance.modal or not compatible_anchor(rel, q) for q in candidates)
                or not compatible_evidence(rel, reference, candidates, log)):
            return None
        if len({q.time for q in candidates}) != 1:
            return None
        from ..totals import _verb_total, _sign
        # A single explicit non-accumulating property remains the legacy
        # anchor (e.g. a stated physical measurement). Inventory events must
        # instead go through the signed holding fold below.
        if (verb_key(rel.verb) == "have" and len(candidates) == 1
                and not candidates[0].is_state
                and _sign(candidates[0].verb, reg, strict=True, measure=candidates[0].measure) is None):
            return resolved_measure, candidates[0]
        value = (_entity_total(scoped, reg, reference.head, resolved_measure, log)
                 if verb_key(rel.verb) == "have" else
                 _verb_total(scoped, reference.head, resolved_measure, rel.verb, log))
        if value is None:
            return None
        return resolved_measure, replace(candidates[0], value=value)

    def already_known(entity, measure, verb, *, label=None, owner=None, reference=None):
        reference = reference or rel.subject_ref
        return any(q.measure.split("[", 1)[0] == measure
                   and verb_key(q.verb) == verb_key(verb)
                   for q in participant_quantities(reference))

    # mining candidate cross-measure-relation-fixes: subjects that use each
    # STANDARD lemma across every relation in the store — the discriminator
    # the SAME-HOLDER SUBTYPE INVERSE branch (below) needs to tell "Rainwater
    # has 4x goats as cows and 2x goats as CHICKENS" (a subtype comparison —
    # 'chicken' is used as a standard by exactly ONE subject, 'rainwater')
    # apart from "Adam eats 3 more pies than BILL. Sierra eats 2x as many
    # pies as BILL." (an ordinary cross-entity comparison sharing a
    # standard — 'bill' is used as a standard by TWO DIFFERENT subjects,
    # 'adam' AND 'sierra': a genuine third-party holder others compare
    # themselves against is never a same-holder subtype of any ONE of them).
    standard_subjects: dict[str, set[ReferenceIdentity]] = {}
    for r in store.by_kind(Relation):
        standard_subjects.setdefault(r.standard, set()).add(r.subject_ref)

    def is_subtype_standard(rel: Relation) -> bool:
        """True only for a standard that structurally LOOKS like a same-
        holder subtype measure, never a separate (named or labeled)
        holder: lexiconed `noun` sense (a name is never in the lexicon at
        all — constitution rule 1, no word list, this reads the pre-
        existing sense data), carries no label (a labeled standard, "jar
        A", is always a genuine distinguishable holder — mining candidate
        labeled-entity-relations), and is used as a standard by exactly
        ONE subject anywhere in this document (the `standard_subjects`
        discriminator above). Descriptors come from typed references: the
        legacy flat projections may omit a correctly preserved owner/label."""
        return (
            not rel.standard_measure and reg.word_in_category(rel.standard, "noun")
            # Declared name/noun homographs ('Iris', 'Lily', 'Henry', ...)
            # in an unqualified relation ("Nora wrote 5x as many books as Iris")
            # are proper-name holders, never same-holder subtype measures.
            and not (
                (entry := reg.lexicon.get(rel.standard)) is not None
                and "name" in entry.senses
                and not rel.standard_qualifier
            )
            # A common noun with its own matching count is already a
            # participant. Inverting the equation must not count that noun.
            and not any(q.measure.partition("[")[0] == rel.measure
                        for q in participant_quantities(rel.standard_ref))
            and not rel.subject_ref.label
            and not rel.standard_ref.label
            and not rel.standard_ref.owner
            and len(standard_subjects.get(rel.standard, ())) <= 1
        )

    for rel in store.by_kind(Relation):
        subject_identity = resolve_reference(rel.subject_ref, pool)
        if subject_identity is None:
            continue
        rel = replace(rel, subject_ref=subject_identity)
        # Goal predicates state target quantities. They are resolved only by
        # `_goal_relation_synth`; borrowing a current holding here would turn
        # "Fia needs 5 fewer than Cato" into an assertion about what Fia has.
        if reg.word_in_category(rel.verb, "goal_predicate"):
            continue
        # Goal-relative relations are resolved only by `_goal_progress_synth`.
        # Treating the reserved sentinel as an ordinary entity would let the
        # bidirectional affine solver materialize a fictitious holder named
        # "$goal:subject$" from the derived current quantity.
        if rel.standard == _GOAL_STANDARD:
            continue
        member_evidence = ()
        if rel.standard_members and any(
            q.entity in rel.standard_members and q.measure.partition("[")[0] == rel.measure
            for q in store.by_kind(Quantity)
        ):
            from ..totals import _combined_standard
            combined = _combined_standard(store, reg, rel, log)
            if not combined or already_known(rel.subject, rel.measure, rel.verb):
                continue
            member_total, member_evidence = combined
        if rel.provenance.scope and (
            rel.provenance.scope.unresolved or rel.provenance.standard_scope.unresolved
        ):
            continue
        # mining candidate temporal-offset-age-recut: a genuinely SELF-
        # referential relation ("he will be 3 times as old as he was 11
        # years ago" — the SAME entity on both sides at two DIFFERENT time
        # offsets) needs a linear solve this synth does not do — decline
        # rather than guess. No existing rule can construct one (every
        # relation-emitting rule gates `distinct: [who, std]`, which —
        # mining candidate labeled-entity-relations — compares (lemma,
        # label) PAIRS, not bare lemma alone: "Jar B has 12 more than jar
        # A" bare-folds subject=standard='jar' but carries two DIFFERENT
        # labels, and is not self-referential at all). Mirroring that same
        # (lemma, label) comparison here, so this is pure defense-in-depth
        # for the genuine bare-lemma-AND-label match — it changes no
        # existing (labeled or unlabeled) relation's resolution.
        if rel.subject_ref == resolve_reference(rel.standard_ref, pool):
            continue
        if rel.standard in (_ANAPHOR_QUANTITY_STANDARD, _ANAPHOR_PRICE_STANDARD):
            # mining candidate anaphoric-multiplier-standards: "twice that
            # much"/"twice this many"/"3 times that price" — a DEMONSTRATIVE
            # standard names no entity at all (the pattern rule's own
            # `standard` is one of the two reserved sentinels above, never
            # a real lemma), so the entity-anchored `anchor_measure` above
            # can never apply. A SIBLING branch, deliberately never folded
            # into the `rel.measure is None` elided-measure branch below
            # (which recovers a measure from a NAMED standard entity's own
            # holdings — a different antecedent shape entirely): binds
            # instead to the UNIQUE compatible fact known from
            # EARLIER sentences document-wide — the same unique-in-play,
            # never-guess discipline every other branch here uses, just
            # scoped to the whole document instead of one entity because
            # there is no entity to scope by. Zero or multiple eligible
            # facts leave the comparison unresolved this round: a
            # derived/aggregate antecedent ("twice that number" referring
            # to the SUM of two counts stated separately) leaves TWO prior
            # facts in play, not one, so it correctly declines rather than
            # guessing which one (or that their sum) is meant.
            #
            # deixis.resolve with the CONSTANT metric is exactly the rule these two
            # branches hand-wrote ("the unique prior fact, or decline"): no candidate
            # can strictly dominate another, so two-or-more always declines. 0-diff by
            # construction. The origo carries only a sentence — the store has no spans
            # — and the RECENCY metric this site obviously wants (the docstring above
            # says so: a two-candidate case is genuinely unresolved) is switched on
            # later as its own gated increment, never here.
            if rel.standard == _ANAPHOR_QUANTITY_STANDARD:
                # An elided amount is a separate role from an overt object.
                # Select its frames explicitly so unit constraints don't
                # narrow unrelated readings of the same verb.
                amount_targets = set()
                if rel.anaphor_same_action:
                    frames = tuple(
                        category for category, roles in reg.selectional_roles.items()
                        if "amount" in roles
                    )
                    amount_targets = {
                        roles["amount"] for _, roles in reg.selectional_frames(rel.verb, frames)
                        if "amount" in roles
                    }

                def compatible_measure(candidate: deixis.Referent, _origo: deixis.Origo) -> bool:
                    measure = candidate.payload.measure
                    category = rel.anaphor_measure_category
                    if category and not reg.word_in_category(measure, category):
                        return False
                    return not amount_targets or any(
                        reg.word_in_category(measure, target) for target in amount_targets
                    )

                def compatible_action(candidate: deixis.Referent, _origo: deixis.Origo) -> bool:
                    verb = candidate.payload.verb
                    category = rel.anaphor_verb_category
                    if category and not reg.word_in_category(verb, category):
                        return False
                    return not rel.anaphor_same_action or verb_key(verb) == verb_key(rel.verb)

                anchor = deixis.resolve(
                    [
                        deixis.Referent(
                            dimension=deixis.DISCOURSE,
                            key=f"{q.entity}·{q.measure}",
                            payload=q,
                            sentence=q.provenance.sentence,
                        )
                        for q in store.by_kind(Quantity)
                        if q.provenance.sentence < rel.provenance.sentence
                    ],
                    deixis.Origo(sentence=rel.provenance.sentence),
                    deixis.constant,
                    filters=(compatible_measure, compatible_action),
                    dimension=deixis.DISCOURSE,
                    journal=log.journal,
                    source="relation-anaphor-quantity",
                )
                if anchor is not None:
                    anchor_q = anchor.payload
                    if not already_known(
                        rel.subject,
                        anchor_q.measure,
                        rel.verb,
                        label=rel.subject_label,
                        owner=rel.subject_owner,
                    ):
                        value = evaluate(
                            f"{rel.factor} * {anchor_q.value} + {rel.offset}", {}, log,
                            source=f"relation-anaphor:{rel.provenance.source}",
                        )
                        out.append(
                            Quantity(
                                provenance=Provenance(
                                    source="synth/relation", sentence=rel.provenance.sentence
                                ),
                                entity=rel.subject, entity_ref=rel.subject_ref, measure=anchor_q.measure, value=value,
                                verb=rel.verb, label=rel.subject_label or None,
                                owner=rel.subject_owner or None,
                            )
                        )
            else:
                anchor = deixis.resolve(
                    [
                        deixis.Referent(
                            dimension=deixis.DISCOURSE,
                            key=str(p.item),
                            payload=p,
                            sentence=p.provenance.sentence,
                        )
                        for p in store.by_kind(Price)
                        if p.provenance.sentence < rel.provenance.sentence
                    ],
                    deixis.Origo(sentence=rel.provenance.sentence),
                    deixis.constant,
                    dimension=deixis.DISCOURSE,
                    journal=log.journal,
                    source="relation-anaphor-price",
                )
                if anchor is not None:
                    anchor_p = anchor.payload
                    # A dimensionless scale preserves the quote's denomination
                    # and package basis. Additive offsets need their own unit
                    # evidence; the legacy relation contract has none.
                    from ..monetary import canonical_currency
                    if (anchor_p.measure and anchor_p.measure != canonical_currency(reg)
                            and rel.offset != 0):
                        continue
                    already_priced = any(
                        p.item == rel.subject and p.verb == rel.verb
                        for p in store.by_kind(Price)
                    )
                    if not already_priced:
                        value = evaluate(
                            f"{rel.factor} * {anchor_p.value} + {rel.offset}", {}, log,
                            source=f"relation-anaphor:{rel.provenance.source}",
                        )
                        out.append(
                            Price(
                                provenance=Provenance(
                                    source="synth/relation", sentence=rel.provenance.sentence
                                ),
                                item=rel.subject, value=value, verb=rel.verb,
                                measure=anchor_p.measure, per=anchor_p.per,
                            )
                        )
            continue
        if rel.standard == _ELIDED_STANDARD:
            # mining candidate elided-comparative-standards: "Boy A holds 7
            # fish. Boy B has three times as many fish in his aquarium." —
            # the pattern rule's own `standard` is the reserved sentinel
            # above (never a real lemma): the text names no comparison
            # entity at all, so `anchor_measure` can never apply (there is
            # no entity to anchor against). Recover the DISCOURSE
            # antecedent structurally instead: the UNIQUE OTHER entity
            # (never the relation's own subject — a repeated self-mention
            # without a demonstrative is not this shape; see
            # arithmetic/anaphoric-multiplier-standard-* for "twice that
            # many") already holding the SAME stated measure in an EARLIER
            # sentence — the same unique-pool-in-play, never-guess
            # discipline every other branch here uses. A stated measure
            # filters candidates to that same measure. The additive
            # fully-elided sibling carries `measure=None`; there the one
            # winning prior Quantity supplies BOTH its holder and measure.
            # Reuses the `quantities` index built above (state overrides
            # event per entity/measure, exactly like every entity-anchored
            # branch here). Zero or two-or-more candidates is ambiguous and
            # declines this round rather than guessing.
            #
            # "never the relation's own subject" is a PRECISION FILTER, not part of the
            # candidate set — so it is expressed as one. deixis.Filter may only SHRINK a
            # candidate set, so no filter can turn a decline into a commit; and stating
            # it this way is what lets the field view show WHICH candidate it removed
            # and why, instead of silently never mentioning it.
            def not_the_subject(referent, _origo, _subject=rel.subject):
                return referent.payload.entity != _subject

            anchor = deixis.resolve(
                [
                    deixis.Referent(
                        dimension=deixis.DISCOURSE,
                        key=f"{ent}·{meas}",
                        payload=q,
                        sentence=q.provenance.sentence,
                    )
                    for (ent, meas), q in quantities.items()
                    if (rel.measure is None or meas == rel.measure)
                    and (not rel.measure_qualifier or q.measure_qualifier == rel.measure_qualifier)
                    and q.provenance.sentence < rel.provenance.sentence
                ],
                deixis.Origo(sentence=rel.provenance.sentence),
                deixis.constant,
                filters=[not_the_subject],
                dimension=deixis.DISCOURSE,
                journal=log.journal,
                source="relation-elided-standard",
            )
            if anchor is not None:
                anchor_q = anchor.payload
                if (not compatible_anchor(rel, anchor_q)
                        or not compatible_evidence(rel, rel.standard_ref, [anchor_q], log)):
                    continue
                resolved_measure = rel.measure or anchor_q.measure
                already = already_known(
                    rel.subject,
                    resolved_measure,
                    rel.verb,
                    label=rel.subject_label,
                    owner=rel.subject_owner,
                )
                if not already:
                    value = evaluate(
                        f"{rel.factor} * {anchor_q.value} + {rel.offset}", {}, log,
                        source=f"relation-elided-standard:{rel.provenance.source}",
                    )
                    if value < 0:
                        continue
                    out.append(
                        Quantity(
                            provenance=relation_provenance(rel, anchor_q),
                            entity=rel.subject, entity_ref=rel.subject_ref, measure=resolved_measure, value=value,
                            **derived_fields(rel, reg),
                            verb=rel.verb,
                            # A fully omitted item inherits the unique standard's
                            # content. An explicit measure can have its own referent.
                            measure_qualifier=(rel.measure_qualifier if rel.measure is not None
                                               else rel.measure_qualifier or anchor_q.measure_qualifier),
                            content_ref=anchor_q.content_ref if rel.measure is None else None,
                            measure_ref=anchor_q.measure_ref if rel.measure is None else None,
                            label=rel.subject_label or None,
                            owner=rel.subject_owner or None,
                        )
                    )
            continue
        if rel.measure is None:
            from ..totals import _resolve_relation
            recovered = _resolve_relation(store, rel, log)
            if recovered is None:
                continue
            rel = recovered
        # resolution is blocked when the target already has a quantity UNDER
        # THE RELATION'S OWN VERB — "Zig wrote 4× as many" plus "Zig wrote
        # 60" describe the SAME writing (re-deriving doubles it); a lose
        # event on top of a have-relation is a CHANGE and stays allowed
        resolved = (rel.measure, member_evidence[0]) if member_evidence else anchor_measure(
            rel.standard,
            rel.standard_measure or rel.measure,
            rel.standard_label,
            rel.standard_owner,
            reference=rel.standard_ref,
        )
        if rel.offset_unit and rel.standard_span:
            # An interval comparison with a denominated offset requires the
            # rate's complete source and the requested unit. Project locally
            # at ask time so it can never supply an unrestricted holding.
            continue
        if rel.offset_unit and resolved and resolved[0] != rel.offset_unit:
            continue
        if rel.standard_span:
            # Only this comparison supplies a horizon. The projected amount
            # is local to its standard and never enters the holdings store.
            unit, amount = rel.standard_span
            rates = [r for r in store.by_kind(Rate)
                     if r.entity == rel.standard and r.measure == rel.measure and r.verb == rel.verb]
            if (len(rates) != 1 or resolved or rel.standard_ref.described
                    or rel.standard_qualifier or rel.provenance.scope or amount <= 0):
                continue
            rate = rates[0]
            if rate.per != unit or rate.provenance.modal or rate.provenance.distributive:
                continue
            # A material modifier can denote the same contents as the
            # partitive. Never drop a qualifier or match a different material.
            if rel.measure_qualifier and (
                not rate.content_ref or not rate.content_ref.resolved or rate.content_ref.described
                or rate.content_ref.head != rel.measure_qualifier
                or not reg.partitive_applies_to(rel.measure, rel.measure_qualifier)
            ):
                continue
            from ..rate_calculation import apply_rate
            resolved = rel.measure, Quantity(
                provenance=rate.provenance, entity=rel.standard, measure=rel.measure, verb=rel.verb,
                value=apply_rate(rate, amount, log, source="comparison/standard-span"),
                content_ref=rate.content_ref,
            )
        if resolved is not None and not all(compatible_anchor(rel, q) for q in (member_evidence or (resolved[1],))):
            resolved = None
        if resolved is not None:
            measure, known = resolved
            if rel.standard_measure:
                measure = rel.measure
            already = already_known(
                rel.subject,
                measure,
                rel.verb,
                label=rel.subject_label,
                owner=rel.subject_owner,
            )
            if not already:
                # mining candidate temporal-offset-age-recut: general form
                # age(subject)+subject_offset = factor*(age(standard)+
                # standard_offset)+offset, solved for the subject. Every
                # pre-existing relation defaults both offsets to 0.0, so
                # this reduces to EXACTLY the prior `factor*known+offset`
                # arithmetic (adding/subtracting a literal 0.0 changes no
                # float result) — byte-identical output for every relation
                # that predates this mechanism.
                amount = member_total if member_evidence else known.value
                value = evaluate(
                    f"{rel.factor} * ({amount} + {rel.standard_offset}) "
                    f"+ {rel.offset} - {rel.subject_offset}", {}, log,
                    source=f"relation:{rel.provenance.source}",
                )
                # A resolved relation is still a cardinal Quantity.  A
                # negative result means the premises are inconsistent; it is
                # not a holding the rest of the engine may safely fold.
                if value < 0:
                    continue
                derived = Quantity(
                    provenance=relation_provenance(rel, known),
                    entity=rel.subject, entity_ref=rel.subject_ref, measure=measure, value=value, verb=rel.verb,
                    **derived_fields(rel, reg),
                    label=rel.subject_label or None,
                    owner=rel.subject_owner or None,
                    measure_qualifier=rel.measure_qualifier or None,
                )
                log.record_derivation(derived, (rel, *(member_evidence or (known,))), "synth/relation")
                out.append(derived)
                continue
        if rel.standard_span or member_evidence:
            # The inverse would turn an interval amount into a flat fact.
            continue
        # SAME-HOLDER SUBTYPE anchor (mining candidate subtype-total-asks):
        # "Sandro has six times as many daughters as sons" — 'son' is NOT
        # another entity's own holding of 'daughter' (the ENTITY anchor
        # above correctly found nothing), it is a DIFFERENT measure the
        # RELATION'S OWN SUBJECT already holds. Strictly additive: reachable
        # only when the entity anchor above found nothing at all — i.e.
        # exactly the relations that decline today — so no existing
        # entity-anchored relation is ever intercepted here first. Guarded
        # by the SAME by-verb re-derivation block as the entity anchor, and
        # blocks re-deriving the SAME (subject, standard) pair once
        # resolved: the fixpoint driver (saturate()) reruns this synth every
        # round, so a chained standard ("son" -> "daughter" -> ... deriving
        # a third subtype from a second-round Quantity) resolves over
        # successive rounds with no extra loop here, and the by_verb guard
        # (rebuilt from the store each round, monotonically growing) makes a
        # cyclic pair decline rather than diverge: with no base-case
        # Quantity anywhere in the chain, neither side is ever found by
        # this lookup, so nothing is ever emitted for it.
        #
        # `qualified_lookup` (mining candidate qualified-measure-keys),
        # not the bare `quantities.get`, when `rel.standard_qualifier` is
        # set: "Sam has 16 red apples. Sam has 12 more green apples than
        # red apples" bare-folds subject/standard to the SAME lemma
        # 'apple' — the standard must resolve against the SPECIFIC
        # qualified sibling ('apple' tagged 'red'), never an arbitrary
        # same-lemma one. The re-derivation guard mirrors `by_verb_labeled`
        # one field over: a QUALIFIED relation checks the qualifier-keyed
        # index instead of the bare one, so deriving the 'green' sibling
        # is never blocked merely because the (unrelated) 'red' sibling
        # already occupies the same bare key under the same verb — every
        # UNQUALIFIED relation (the overwhelming existing case) keeps the
        # exact original `by_verb` check, byte-identical.
        subtype_known = (
            None
            if rel.standard_measure or rel.subject_ref.owner or rel.standard_ref.owner
            else qualified_lookup(
                rel.subject,
                rel.standard,
                rel.standard_qualifier,
            )
        )
        already_derived = any(
            q.measure.split("[", 1)[0] == rel.measure
            and q.measure_qualifier == (rel.measure_qualifier or None)
            and verb_key(q.verb) == verb_key(rel.verb)
            for q in participant_quantities(rel.subject_ref)
        )
        if (
            subtype_known is not None
            and not rel.provenance.scope
            and compatible_anchor(rel, subtype_known)
            and not already_derived
        ):
            # The shared lookup has already folded this exact standard:
            # state plus signed events for holdings, or all matching events
            # for an activity. It selects the item qualifier before folding,
            # so another class cannot inflate this anchor. Mixed-time or
            # unclassified evidence leaves the lookup unresolved.
            anchor_value = subtype_known.value
            value = evaluate(
                f"{rel.factor} * {anchor_value} + {rel.offset}", {}, log,
                source=f"relation-subtype:{rel.provenance.source}",
            )
            if value < 0:
                continue
            # a 3+-way qualified chain (mining candidate qualified-measure-
            # keys): once (subject, measure) already has a collision-split
            # sibling in the store, a bare-keyed emission here would never
            # collide with it (different key entirely) and so would never
            # get bracketed — pre-bracket it instead, landing it alongside
            # its siblings with nothing left to collide over. The first
            # sibling of a pair (no split yet) stays bare, letting facts.py's
            # ordinary same-key admission perform that FIRST split exactly
            # as before this candidate existed.
            derived_measure = (
                f"{rel.measure}[{rel.measure_qualifier}]"
                if rel.measure_qualifier and (rel.subject, rel.measure) in already_split_bases
                else rel.measure
            )
            derived = Quantity(
                provenance=relation_provenance(rel, subtype_known),
                entity=rel.subject, entity_ref=rel.subject_ref, measure=derived_measure, value=value, verb=rel.verb,
                measure_qualifier=rel.measure_qualifier or None,
                owner=rel.subject_owner or None,
            )
            log.record_derivation(derived, (rel, subtype_known), "synth/relation")
            out.append(derived)
            continue
        if subtype_known is not None:
            # The standard-side quantity already exists.  Once the forward
            # relation has also been materialized, falling through to the
            # inverse branch would restate that same anchor under the
            # relation's verb and make state folds count it twice.
            continue
        # SAME-HOLDER SUBTYPE INVERSE (mining candidate cross-measure-
        # relation-fixes): the mirror of the forward branch just above —
        # "Mr. Rainwater has 9 cows. He has 4 times as many goats as cows
        # and 2 times as many goats as chickens. How many chickens does he
        # have?" The first relation's forward hop derives Rainwater's own
        # 'goat' quantity (36); the SECOND relation states that SAME 'goat'
        # measure again as ITS OWN subject-side quantity, with 'chicken' —
        # a subtype, not another holder — as the (still unknown) standard.
        # subject_known = the RELATION'S OWN measure, already resolved for
        # this SAME subject (by an earlier round's forward hop, or a
        # sibling relation) -> solve standard = (subject − offset) / factor,
        # entity-KEYED ON THE SAME SUBJECT (never a separate holder).
        # `is_subtype_standard` (defined above) is the load-bearing gate:
        # it is what tells this shape apart from an ORDINARY cross-entity
        # relation whose standard just happens to have no known quantity
        # YET either ("Jeff has twice as many marbles as Ann. Jeff has 10
        # marbles.") — there `rel.standard` is a NAME ('ann'), never
        # lexiconed with sense 'noun', so this branch never fires and the
        # EXISTING cross-entity INVERSE branch below (which correctly keys
        # the new Quantity on `rel.standard` as an ENTITY, not a measure)
        # is the only one that ever resolves it. The bare `noun`-sense
        # check ALONE is not enough — some names collide with common-noun
        # homonyms ("Bill" the person / 'bill' the lexiconed noun, "Jar A"
        # / "Jar B" both bare-lemma 'jar') — so `is_subtype_standard` ALSO
        # requires no label on either side (a labeled standard is always a
        # genuine distinguishable holder) and that the standard is used by
        # exactly one subject across every relation in the document (a
        # standard two different subjects both compare themselves against,
        # like 'bill', is a shared THIRD-PARTY holder, never a subtype of
        # either one). Without this gate, this branch would misfire on an
        # ordinary cross-entity relation whose subject-side measure is
        # already known, minting a nonsense Quantity(entity=Jeff,
        # measure='ann', ...) — a measure that is a person's name. Same
        # unique-in-play, never-guess discipline as every other branch
        # here: a zero factor, or a (subject, standard) pair already
        # resolved under this verb, skips rather than re-derives.
        #
        # `qualified_lookup`, not the bare `quantities.get` (mining
        # candidate qualified-measure-keys): when `rel.measure` and
        # `rel.standard` bare-fold to the SAME lemma with two DIFFERENT
        # qualifiers ("50 fewer BASEBALL cards than FOOTBALL cards" —
        # `is_subtype_standard` reads exactly true for this shape, same
        # lemma, no labels, single subject), the bare lookup would happily
        # grab ANY other same-lemma sibling holding this entity has (e.g.
        # an unrelated 'hockey' card count) and treat it as the subject's
        # OWN 'baseball' quantity — a genuine confident-wrong. The
        # qualifier-aware lookup correctly returns None instead (no
        # 'baseball' quantity is actually known), declining this hop
        # exactly like the unqualified branch already declines an
        # unresolvable one. Every UNQUALIFIED relation keeps the exact
        # original bare-lookup result, byte-identical.
        subject_known = qualified_lookup(rel.subject, rel.measure, rel.measure_qualifier)
        already_inverse_derived = any(
            q.measure.split("[", 1)[0] == rel.standard
            and q.measure_qualifier == (rel.standard_qualifier or None)
            and verb_key(q.verb) == verb_key(rel.verb)
            for q in participant_quantities(rel.subject_ref)
        )
        if (
            subject_known is not None
            and not rel.provenance.scope
            and compatible_anchor(rel, subject_known)
            and rel.factor != 0
            and is_subtype_standard(rel)
            and not already_inverse_derived
        ):
            value = evaluate(
                f"({subject_known.value} - {rel.offset}) / {rel.factor}", {}, log,
                source=f"relation-subtype-inverse:{rel.provenance.source}",
            )
            derived_standard_measure = (
                f"{rel.standard}[{rel.standard_qualifier}]"
                if rel.standard_qualifier and (rel.subject, rel.standard) in already_split_bases
                else rel.standard
            )
            derived = Quantity(
                provenance=relation_provenance(rel, subject_known),
                entity=rel.subject, entity_ref=rel.subject_ref, measure=derived_standard_measure, value=value, verb=rel.verb,
                measure_qualifier=rel.standard_qualifier or None,
            )
            log.record_derivation(derived, (rel, subject_known), "synth/relation")
            out.append(derived)
            continue
        # INVERSE: the subject is known, the standard is not — solve
        # standard = (subject − offset) / factor ("If Zig wrote 60, and Zig
        # wrote four times as many as Flo…"). `not is_subtype_standard(rel)`
        # (mining candidate cross-measure-relation-fixes): this branch's
        # own emit keys the new Quantity's ENTITY on `rel.standard` —
        # correct when `rel.standard` is a genuine second holder (a NAME
        # like 'flo', or a LABELED common noun like "Jar A"), but the
        # SAME-HOLDER SUBTYPE INVERSE branch just above is what must claim
        # an unlabeled, singly-referenced noun-sensed standard (e.g.
        # 'chicken') instead: those never reach here anyway once that
        # branch's own condition is satisfied (it `continue`s first), but
        # on a LATER fixpoint round — once its own by_verb guard blocks
        # re-deriving the (subject, standard) pair it already resolved —
        # this branch would otherwise still fire unguarded and mint a
        # second, nonsense Quantity(entity='chicken', measure='goat', ...)
        # (a measure noun standing in as an entity). Sharing the identical
        # `is_subtype_standard` predicate (rather than a separately-tuned
        # condition) is what keeps the two branches mutually exclusive.
        resolved = anchor_measure(
            rel.subject,
            rel.measure,
            rel.subject_label,
            rel.subject_owner,
            reference=rel.subject_ref,
        )
        if (
            resolved is not None
            and compatible_anchor(rel, resolved[1])
            and (not rel.offset_unit or rel.offset_unit == resolved[0])
            and rel.factor != 0
            and (rel.provenance.scope or not is_subtype_standard(rel))
        ):
            measure, known = resolved
            measure = rel.standard_measure or measure
            already = already_known(
                rel.standard,
                measure,
                rel.verb,
                label=rel.standard_label,
                owner=rel.standard_owner,
                reference=rel.standard_ref,
            )
            if not already:
                # mining candidate temporal-offset-age-recut: the same
                # general equation, solved for the standard — see the
                # forward branch's comment above for the byte-identical-
                # at-zero-offsets argument.
                value = evaluate(
                    f"(({known.value} + {rel.subject_offset}) - {rel.offset}) "
                    f"/ {rel.factor} - {rel.standard_offset}", {}, log,
                    source=f"relation-inverse:{rel.provenance.source}",
                )
                if value < 0:
                    continue
                derived = Quantity(
                    provenance=relation_provenance(rel, known, inverse=True),
                    entity=rel.standard, entity_ref=rel.standard_ref, measure=measure, value=value, verb=rel.verb,
                    **derived_fields(rel, reg, inverse=True),
                    label=rel.standard_label or None,
                    owner=rel.standard_owner or None,
                    measure_qualifier=(rel.standard_qualifier if rel.standard_measure else rel.measure_qualifier) or None,
                )
                log.record_derivation(derived, (rel, known), "synth/relation")
                out.append(derived)
    return out


def _bare_age_anchor_synth(store: FactStore, reg: Registry, log: ArithmeticLog) -> list[Fact]:
    """"If Sherry is 25, how old is Randolph?" (mining candidate age-
    equative-recut) — the leading-'if' clause split turns the
    conditional's age statement into an ordinary premise, "Sherry is 25":
    a copula with a BARE stated number and NO measure noun ('years old'
    never appears). learn.py's generic SVO fold has nowhere to put a
    noun-less value, so it falls all the way to a valueless Predication
    (dobj holding the number's own surface/fold, e.g. '25') — an age
    relation chain (times-as-old-as, times-comparative-age-relation,
    anchored-relation-postfix, ...) needs a Quantity to anchor on, not a
    Predication, so this shape left the whole chain unanchored.

    GATED for decline-safety, not merely convenience: fires ONLY when the
    Predication's subject is already the subject or standard of an
    `age_measure`-category Relation ELSEWHERE in the document — a bare
    copula number in a non-age document (no such Relation exists) can
    never become an age, so this can never misfire on an unrelated "if X
    is 5" premise. The measure itself is read off that Relation (never a
    hardcoded 'year' literal — constitution rule 1; `reg.word_in_category`
    against the pack-declared `age_measure` category mirrors `currency`'s
    reference implementation in answer.py). Also declines (never guesses)
    when the dobj doesn't parse as a plain numeral — a word-form number
    ('twenty-five') is a separate, unbuilt reading. Emits the SAME
    Quantity shape arithmetic/stated-age's pattern rule does (an
    age-measure Quantity, no `occurrence` — a state), at the Predication's
    OWN sentence, so guards.py's value-accounting sees the stated number
    as read via the ordinary "a fact from this sentence carries the
    value" path — no accounting change needed."""
    out: list[Fact] = []
    age_relations = [
        r for r in store.by_kind(Relation)
        if reg.word_in_category(r.measure, "age_measure")
    ]
    if not age_relations:
        return out
    entity_measure: dict[str, str] = {}
    for r in age_relations:
        entity_measure.setdefault(r.subject, r.measure)
        entity_measure.setdefault(r.standard, r.measure)
    known = {(q.entity, q.measure) for q in store.by_kind(Quantity)}
    for p in store.by_kind(Predication):
        if p.verb != "be" or not p.polarity or p.dobj is None:
            continue
        measure = entity_measure.get(p.subject)
        if measure is None or (p.subject, measure) in known:
            continue
        try:
            value = float(p.dobj)
        except (TypeError, ValueError):
            continue
        out.append(
            Quantity(
                provenance=Provenance(
                    source="synth/bare-age-anchor",
                    sentence=p.provenance.sentence,
                    temporal_perspective=p.provenance.temporal_perspective,
                ),
                entity=p.subject, measure=measure, value=value, verb=p.verb,
            )
        )
    return out


def _anchor_quantity_synth(store: FactStore, reg: Registry, log: ArithmeticLog) -> list[Fact]:
    """Resolve AnchorQuantity's bare-numeral placeholder (mining candidate
    elided-measure-anchors: "Quinn catches twice the amount of frogs as
    Alster WHO CAUGHT 2", "...if Kristen HAS 12?") against the UNIQUE
    measure already in play for that entity — a sibling Relation naming
    the entity as its subject or standard (the relation's OWN stated
    measure, e.g. "twice the amount of FROGS as Alster"), or the entity's
    own other stated Quantity measure. Zero or two-or-more candidates is
    ambiguous and declines this round — never a guess, the SAME
    unique-pool-in-play discipline `_relations_synth` (increment 85)
    already applies to elided-measure RELATIONS.

    A Relation whose OWN measure is itself still an unresolved elided
    sentinel (`rel.measure is None`, increment 85's shape) contributes NO
    candidate — it hasn't been recovered yet either, and guessing off an
    unresolved sibling would compound two guesses into one; it resolves
    on a LATER round with no extra loop here, exactly like
    `_relations_synth`'s own re-run-each-round design (`saturate()` is the
    fixpoint driver for both).

    A target entity that ALREADY holds a Quantity under the anchor's OWN
    verb blocks re-deriving (the same re-derivation guard `_relations_
    synth` applies) — re-deriving a known holding would double it."""
    out: list[Fact] = []
    resolved = {
        (q.entity, q.verb, q.occurrence, q.time)
        for q in store.by_kind(Quantity)
        if q.provenance.source == "synth/anchor-quantity"
    }
    measures_by_entity: dict[str, set[str]] = {}
    for q in store.by_kind(Quantity):
        measures_by_entity.setdefault(q.entity, set()).add(q.measure)
    for rel in store.by_kind(Relation):
        if rel.measure is None:
            continue
        measures_by_entity.setdefault(rel.subject, set()).add(rel.measure)
        measures_by_entity.setdefault(rel.standard, set()).add(rel.measure)
    known_by_verb = {(q.entity, q.measure, q.verb) for q in store.by_kind(Quantity)}
    for anchor in store.by_kind(AnchorQuantity):
        identity = (anchor.entity, anchor.verb, anchor.occurrence, anchor.time)
        if identity in resolved:
            continue
        # A REFERENTIAL origo (the entity), not a positional one, over bare measure
        # strings that carry no coordinates — sorted, so the set's iteration order can
        # never decide the binding. Constant metric => byte-identical to the
        # `len(candidates) != 1` it replaces.
        winner = deixis.resolve(
            [
                deixis.Referent(dimension=deixis.DISCOURSE, key=m)
                for m in sorted(measures_by_entity.get(anchor.entity, set()))
            ],
            deixis.Origo(sentence=anchor.provenance.sentence),
            deixis.constant,
            dimension=deixis.DISCOURSE,
            journal=log.journal,
            source="synth/anchor-quantity",
        )
        if winner is None:
            continue
        measure = winner.key
        if (anchor.entity, measure, anchor.verb) in known_by_verb:
            continue  # already has a quantity under this verb — would double it
        out.append(
            Quantity(
                provenance=Provenance(
                    source="synth/anchor-quantity",
                    sentence=anchor.provenance.sentence,
                    temporal_perspective=anchor.provenance.temporal_perspective,
                ),
                entity=anchor.entity, measure=measure, value=anchor.value,
                verb=anchor.verb, occurrence=anchor.occurrence, time=anchor.time,
                owner=anchor.owner, qualifier=anchor.qualifier, label=anchor.label,
            )
        )
    return out


def split_total(total, rel: Relation, log: ArithmeticLog):
    """Evaluate a two-member equation after its caller has established the population."""
    standard_value = evaluate(
        "(total - offset) / (1 + factor)",
        dict(total=total, offset=rel.offset, factor=rel.factor), log,
        source="synth/sum-constraint",
    )
    subject_value = evaluate(
        "total - standard", dict(total=total, standard=standard_value), log,
        source="synth/sum-constraint",
    )
    return standard_value, subject_value


def _compatible_sum(total: GroupTotal, rel: Relation, store: FactStore, reg: Registry) -> bool:
    """An unrestricted pair cannot supply a different lot, activity or occasion."""
    left, right = total.provenance, rel.provenance
    group = left.group_scope
    if (total.restricted or left.scope or right.scope or right.standard_scope
            or left.modal or right.modal or left.temporal != right.temporal
            # A place modifying the named roster is not a third member.
            # Restrictions on the amount itself still block a bare sum.
            or group and (group.anchor or group.temporal or group.site and not total.members)
            or rel.measure_qualifier or rel.standard_qualifier or rel.standard_members
            or rel.subject == rel.standard or rel.factor == -1):
        return False
    if _verb_key(total.verb, reg) != _verb_key(rel.verb, reg):
        return False
    def perspective(fact):
        source = fact.provenance
        return logic_perspective(source.temporal_perspective
                                 or store.comparison_heads.get((source, fact.verb)), reg)

    stated, compared = perspective(total), perspective(rel)
    if stated and compared and stated != compared:
        return False
    if total.members is not None:
        return (total.identifies_pair(rel.subject, rel.standard)
                and not rel.subject_ref.described and not rel.standard_ref.described)
    # An unresolved reference or individual label cannot stand for a pair.
    return total.scope is None


def _sum_constraint_synth(store: FactStore, reg: Registry, log: ArithmeticLog) -> list[Fact]:
    """sum-constraint linear systems (mining candidate sum-constraint-
    relations): "Anais has 30 more toys than Kamari. There are 160 toys
    altogether." — a Relation (subject = factor*standard + offset) plus a
    GroupTotal over the SAME measure jointly commit to a unique 2x2 linear
    solve neither fact alone determines:

        standard = (T - offset) / (1 + factor)
        subject  = T - standard

    Fires ONLY when exactly one Relation and exactly one compatible GroupTotal
    share a measure. Explicit or resolved members must be precisely the
    two relation endpoints. A named scope without members is local to
    that holder. Standalone totals retain the uniqueness checks. NEITHER the
    relation's subject nor its standard may already hold a Quantity of that
    measure (from anywhere — the ordinary
    relation-resolution path, an earlier round of this very plugin, or a
    stated holding): an existing holder means either the ordinary
    arithmetic/relation-to-quantity path already solved it, or a THIRD
    entity is also implicated and this plugin must never guess which
    entities the stated total actually spans. `factor == -1` is the
    degenerate case (the two terms cancel to a constant, not a sum) and
    also declines. A negative solution declines too — never commit a
    physically impossible split.

    Deliberately scoped to exactly TWO holders per total (a three-entity
    chain — two relations plus one total — is a named, separate increment,
    not this one)."""

    out: list[Fact] = []
    totals_by_measure: dict[str, list[GroupTotal]] = {}
    for gt in store.by_kind(GroupTotal):
        totals_by_measure.setdefault(gt.measure, []).append(gt)
    for row in store.by_kind(GroupClaim):
        scope = row.provenance.group_scope
        if row.kind == "quantity" and scope and scope.selected == "collective" and not row.allocation:
            totals_by_measure.setdefault(row.measure, []).append(
                GroupTotal(row.provenance, row.measure, row.value, verb=row.verb, members=row.members)
            )
    relations_by_measure: dict[str, list[Relation]] = {}
    all_relations = list(store.by_kind(Relation))
    for rel in all_relations:
        if rel.standard_measure:
            continue
        relations_by_measure.setdefault(rel.measure, []).append(rel)

    for measure, totals in totals_by_measure.items():
        if len(totals) != 1:
            continue  # more than one stated total for this measure — ambiguous
        (total,) = totals
        # mining candidate sum-constraint-premise-surfaces: an EXACT
        # measure-key match first (unchanged), plus a bridged match via the
        # pre-existing interchangeable-category machinery
        # (_resolve_measure_against, answer.py — the SAME 'money'->'dollar'
        # bridge a bare how-much ask already uses) for a relation whose own
        # measure word is a CURRENCY-CATEGORY generic ("three times as
        # much MONEY as") while the group total states a SPECIFIC bare '$N'
        # denomination ("a combined total of $150" resolves to the DATA
        # measure 'dollar' via senses.py's currency-amount noun reading).
        # Both are always unioned (never short-circuited on the exact
        # match alone) so a genuinely ambiguous pairing — an exact-measure
        # relation AND a separately bridged one both present — still
        # declines via the `len(rels) != 1` check below, exactly like two
        # exact-measure relations already do.
        exact_rels = relations_by_measure.get(measure, [])
        bridged_rels = [
            r for r in all_relations
            if r.measure != measure
            and _resolve_measure_against(r.measure, {measure}, reg, journal=log.journal) == measure
        ]
        rels = exact_rels + bridged_rels
        # Keep competing comparisons visible. Compatibility may reject the
        # sole candidate, never use proximity to break a same-measure tie.
        def compatible_pair(candidate, _origo):
            return _compatible_sum(total, candidate.payload, store, reg)

        winner = deixis.resolve(
            [deixis.Referent(deixis.DISCOURSE, (r.subject, r.standard, r.measure, r.verb),
                             r, sentence=r.provenance.sentence) for r in rels],
            deixis.Origo(sentence=total.provenance.sentence),
            deixis.constant, dimension=deixis.DISCOURSE, journal=log.journal,
            filters=(compatible_pair,) if len(rels) == 1 else (),
            source="sum-constraint-participants",
        )
        if winner is None:
            continue
        rel = winner.payload
        holders = {q.entity for q in store.by_kind(Quantity) if q.measure == measure}
        if holders - {rel.subject, rel.standard}:
            continue  # a third entity holds this measure — never guess the span
        # mining candidate anaphoric-multiplier-standards: a THIRD relation
        # touching either of this relation's two entities is the SAME
        # three-entity-chain case the docstring already declines for
        # (Stacy=4xSteve, Steve=2xSkylar, 1100 total — a chain, not a
        # 2-holder split), but the `holders` check above alone cannot see
        # it: the other relation's OWN measure can still be unresolved
        # (e.g. an anaphoric-standard Relation, `measure is None`, that
        # hasn't recovered its measure yet) and so never lands in this
        # `measure`'s own bucket, leaving the chain invisible to
        # `relations_by_measure`. Checking every OTHER relation's subject/
        # standard directly (regardless of ITS OWN measure) closes that
        # gap without narrowing anything: an ordinary isolated 2-holder
        # relation (the overwhelming common case) has no other relation
        # naming either of its entities, so this adds zero new declines
        # there.
        if any(
            other is not rel and (rel.subject in (other.subject, other.standard)
                                   or rel.standard in (other.subject, other.standard))
            for other in store.by_kind(Relation)
        ):
            continue  # a third relation also implicates one of these two entities — a chain, not a 2-holder split
        if rel.subject in holders or rel.standard in holders:
            continue  # already resolved (or resolving) elsewhere — nothing to do
        standard_value, subject_value = split_total(total.value, rel, log)
        if standard_value < 0 or subject_value < 0:
            continue
        if whole_shares_required(measure, reg) and not (
            standard_value.is_integer() and subject_value.is_integer()
        ):
            continue  # Neither side of a discrete split can be rounded.
        out.append(
            Quantity(
                provenance=Provenance(
                    source="synth/sum-constraint",
                    sentence=rel.provenance.sentence,
                    temporal_perspective=rel.provenance.temporal_perspective,
                    assumption=rel.provenance.assumption or total.provenance.assumption,
                ),
                entity=rel.standard, measure=measure, value=standard_value, verb=rel.verb,
                owner=rel.standard_owner or None,
            )
        )
        out.append(
            Quantity(
                provenance=Provenance(
                    source="synth/sum-constraint",
                    sentence=rel.provenance.sentence,
                    temporal_perspective=rel.provenance.temporal_perspective,
                    assumption=rel.provenance.assumption or total.provenance.assumption,
                ),
                entity=rel.subject, measure=measure, value=subject_value, verb=rel.verb,
                owner=rel.subject_owner or None,
            )
        )
    return out
