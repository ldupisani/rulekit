"""`logic-verdict` — The FOLIO embedded-declarative verdict, from phrase-keyed atoms.

Scoped verbal evidence carries its aspect and recurrence through proof and reductio.

⚠ TIME-SCOPED: this consumer lived BELOW the temporal origo, so it has
always received the time-FILTERED store. It registers `time_scoped=True`
and is dispatched after the origo; without the flag it would silently
answer from unfiltered facts.
"""

from __future__ import annotations

from ..membership import asserted_memberships
from ..models.core import VerbalPredicate
from ..models.logic import predicate_fields, predicate_key, predicate_supports, predicate_text
from . import ConsumerContext, consumer
from .class_measures import membership


def _role_claim(ctx, atom, pred, requested):
    """Check the complete role restriction, including the article on its site.

    The role reader keeps the indefinite site marker in the class key.
    A question span instead carries articles on its units. Compare the two
    representations only at the boundary declared by the typed role.
    """
    from ..patterns import _canonical_phrase, definite_tails
    from ..temporal import asserted_in_perspective

    span = ctx.match.slots.get("pred")
    if ("copula" not in ctx.match.slots or not isinstance(span, tuple)
            or not isinstance(pred, str) or not atom.polarity or atom.provenance.modal
            or not asserted_in_perspective(
                atom, ctx.store, ctx.query.get("evidence_temporal_perspective"), ctx.reg)):
        return False
    if requested:
        # A definite site does not make the bearer the unique holder of
        # the office. Verify each definite description at its own attachment.
        reading = next((r for r in ctx.premises
                        if r.sentence_index == atom.provenance.sentence), None)
        if not reading or not requested.issubset(definite_tails(tuple(reading.units), reading, ctx.reg)):
            return False
    if pred == atom.role:
        return True
    prefix = f"{atom.role} {atom.site_relation} "
    if not pred.startswith(prefix) or not atom.pred.startswith(prefix):
        return False
    # A leading article on the profession cannot identify the institution.
    articles = [u for i, u in enumerate(span) if u.sense() == "article"
                and _canonical_phrase(span[:i]) == prefix.rstrip()]
    if len(articles) != 1:
        return False
    if not atom.indef_obj:
        # A definite witness also establishes existence at an indefinite site.
        return atom.pred == pred
    marker, _, restriction = atom.pred[len(prefix):].partition(" ")
    return (ctx.reg.unit_in_category(articles[0], "indefinite_article")
            and ctx.reg.word_in_category(marker, "indefinite_article")
            and pred == prefix + restriction)


@consumer("logic-verdict", time_scoped=True,
    batch_kinds=(),
    fact_kinds=("Atom", "GroupClaim", "Predication", "Quantified", "VerbalRelation"),
    selectors=(asserted_memberships, membership),
)
def logic_verdict(ctx: ConsumerContext):
    from ..answer import Answer, AnswerProof, ProofStep, SemanticNode

    # The FOLIO-style embedded-declarative verdict: "Is it true that
    # <subject> <predicate phrase>?" — answered ONLY from phrase-keyed
    # logic facts (model.Atom, emitted by packs/logic extraction rules and
    # the packs/logic synth chain), never from the generic SVO fold, whose
    # head-lemma facts drop qualifiers ("opera singer" -> 'singer') and
    # would make this consumer a confident-wrong machine (Phase 0a).
    #
    # FULL READ IS VERIFIED, NOT ASSUMED: the ask's final span runs to the
    # sentence end by construction, but the wrapper tokens and subject sit
    # outside it — every meaningful question unit must be in the match's
    # consumed set, the b1db917/b5655ca lesson generalized from names to
    # ALL value kinds ("Is Mary a student AT YALE?" declines).
    from ..model import Atom
    from ..patterns import SKIPPABLE_SENSES

    unread = [
        u.surface
        for u in ctx.question.units
        if u.sense() not in SKIPPABLE_SENSES and u.uid not in ctx.match.consumed
    ]
    if unread:
        return Answer(
            "decline", None,
            f"question states {unread!r} but the logic query never read it",
        )
    entity = ctx.query["entity"]
    pred = predicate_key(ctx.query)
    pol = ctx.query.get("polarity", "true") == "true"
    # Phase 0 (composition-design.md): a definite-DESCRIPTION question
    # ('…the football club?') is never satisfied by an indefinite
    # premise ('…a football club') — the shared flat key hides the
    # article, so the bit rides on the atom and the ask field
    from ..patterns import definite_tails, field_definite_common

    q_defcom = field_definite_common(ctx.ask, "pred", ctx.match, ctx.question, ctx.reg)
    requested = {
        tail for span in ctx.match.slots.values() if isinstance(span, tuple)
        for tail in definite_tails(span, ctx.question, ctx.reg)
    } if q_defcom else set()
    if pol and not q_defcom:
        from .group_evidence import member_echo
        member = member_echo(ctx, entity, pred)
        if member is not None:
            return member
    from ..membership import asserted_memberships
    period = ctx.query.get("evidence_temporal_perspective")
    if "copula" in ctx.match.slots and any(
        f.entity == entity and f.role and (pred == f.role or _role_claim(ctx, f, pred, requested))
        and any(not row.polarity for row in asserted_memberships(ctx.store, ctx.reg, entity, f.role, period))
        for f in ctx.store.by_kind(Atom)
    ):
        return Answer("decline", None, "conflicting role claims at the requested time")
    refused_role = False
    for f in ctx.store.by_kind(Atom):
        if f.entity == entity and f.role and f.site and f.site_relation:
            if _role_claim(ctx, f, pred, requested):
                value = "yes" if pol else "no"
                claim = SemanticNode("Atom", (("entity", entity), ("pred", pred), ("polarity", pol)))
                conclusion = SemanticNode("Verdict", (("value", value),))
                return Answer("verdict", value, "the stated role supports the claim at this time",
                              AnswerProof(claim, (ProofStep("situated-role", conclusion, (f,)),)))
            refused_role |= f.pred == pred
            continue
        if q_defcom and f.indef_obj and not (requested and requested.issubset(f.definite_tails or ())):
            continue
        if f.entity == entity and predicate_supports(f.pred, pred, f.polarity):
            # open-world, polarity-aware: a stored negative answers 'no'
            # to the positive question and 'yes' to the negated one; the
            # ABSENCE of a fact is never falsity — that is 'undetermined'
            proof = None
            if "aspect" in ctx.query:
                query = SemanticNode("Atom", (("entity", entity), *predicate_fields(pred), ("polarity", pol)))
                verdict = "yes" if f.polarity == pol else "no"
                proof = AnswerProof(query, (ProofStep(
                    "verbal-evidence", SemanticNode("Verdict", (("value", verdict),)),
                    (f,), "the named participant and scoped activity match",
                ),))
            elif isinstance(pred, str) and f.polarity and f.provenance.sentence < 0:
                # Only display a derivation when its exact class path is
                # recoverable. Other derivations retain their own provenance.
                from .class_measures import Incomplete, membership
                try:
                    path = membership(ctx.store, ctx.reg, entity, pred)
                except Incomplete:
                    path = ()
                if path and path[-1] is f:
                    query = SemanticNode("Atom", (("entity", entity), ("pred", pred), ("polarity", pol)))
                    conclusion = SemanticNode("Verdict", (("value", "yes" if pol else "no"),))
                    proof = AnswerProof(query, (ProofStep("membership", conclusion, tuple(path)),))
            return Answer(
                "verdict",
                "yes" if f.polarity == pol else "no",
                f"logic atom {f.entity!r} {predicate_text(f.pred)} "
                f"({'+' if f.polarity else '-'}) via {f.provenance.source}",
                proof,
            )
    # Phase 0 composes with the reductio: a definite-DESCRIPTION question
    # refuses indefinite premises in the loop above, but a hypothesis
    # admitted into the trial store would COLLIDE with those same refused
    # atoms and answer through the back door (caught by
    # test_article_compatibility, not by any corpus). No reductio for a
    # definite-description question.
    if q_defcom and requested and ctx.query.get("direct_verb"):
        # Flat predicate keys lose articles. Recover the definite complement
        # from the same structured relation, never through reductio.
        from ..model import VerbalRelation
        from ..temporal import asserted_in_perspective
        matches = [r for r in ctx.store.by_kind(VerbalRelation)
                   if r.entity == entity and r.verb == ctx.query["direct_verb"] and r.prep
                   and not r.provenance.modal and r.provenance.sentence >= 0
                   and f"{r.prep} {r.obj}" == ctx.query["direct_obj"] and requested == {r.obj}
                   and asserted_in_perspective(r, ctx.store, period, ctx.reg)]
        if len(matches) == 1 and not ctx.store.collisions:
            row, = matches
            reading = ctx.premises[row.provenance.sentence]
            if row.obj in definite_tails(tuple(reading.units), reading, ctx.reg):
                claim = SemanticNode("VerbalQuery", (("entity", entity), ("pred", pred)))
                return Answer("verdict", "yes" if row.polarity == pol else "no",
                              "the source identifies the same definite complement",
                              AnswerProof(claim, (ProofStep("verbal-entailment", claim, (row,)),)))
    if q_defcom or refused_role:
        return Answer("verdict", "undetermined", "no logic fact decides it")
    # Direct verbal yes/no ask ("Does Mary live in Rome?", "Does Mary work in Rome?"):
    # check explicit VerbalRelation and source-verified Predication facts only when
    # the ask explicitly opted in via `direct_verb`.
    direct_verb = ctx.query.get("direct_verb")
    if direct_verb:
        from ..model import Predication, VerbalRelation

        direct_obj = (ctx.query.get("direct_obj") or "").strip()
        target_phrase = f"{direct_verb} {direct_obj}".strip()
        # Habitual/frequency verbal denial & always-affirmation for direct
        # verbal asks ("Tom never eats meat. Does Tom eat meat?" -> no;
        # "Tom always reads books. Does Tom read books?" -> yes).
        for atom in ctx.store.by_kind(Atom):
            if atom.entity == entity and isinstance(atom.pred, VerbalPredicate) and atom.pred.phrase == target_phrase:
                if not atom.polarity and atom.pred.frequency in ("", "none") and not atom.pred.recurrence and not atom.pred.site:
                    verdict = "no" if pol else "yes"
                    qn = SemanticNode("VerbalQuery", (("entity", entity), ("verb", direct_verb), ("obj", direct_obj)))
                    return Answer(
                        "verdict", verdict,
                        f"verbal denial {atom.entity!r} {atom.pred.phrase} via {atom.provenance.source}",
                        AnswerProof(qn, (ProofStep("verbal-denial", qn, (atom,), "stated verbal denial"),)),
                    )
                if atom.polarity and atom.pred.aspect == "habitual" and atom.pred.frequency == "always" and not atom.pred.recurrence and not atom.pred.site:
                    verdict = "yes" if pol else "no"
                    qn = SemanticNode("VerbalQuery", (("entity", entity), ("verb", direct_verb), ("obj", direct_obj)))
                    return Answer(
                        "verdict", verdict,
                        f"verbal affirmation {atom.entity!r} {atom.pred.phrase} via {atom.provenance.source}",
                        AnswerProof(qn, (ProofStep("verbal-affirmation", qn, (atom,), "stated habitual always"),)),
                    )
        for vr in ctx.store.by_kind(VerbalRelation):
            if vr.entity != entity or vr.verb != direct_verb:
                continue
            combined_obj = f"{vr.prep} {vr.obj}".strip() if vr.prep else vr.obj
            if combined_obj == direct_obj or vr.obj == direct_obj:
                verdict = "yes" if vr.polarity == pol else "no"
                qn = SemanticNode("VerbalQuery", (("entity", entity), ("verb", direct_verb), ("obj", direct_obj)))
                return Answer(
                    "verdict", verdict,
                    f"verbal relation {vr.entity!r} {vr.verb} {combined_obj} via {vr.provenance.source}",
                    AnswerProof(qn, (ProofStep("verbal-entailment", qn, (vr,), "stated verbal relation"),)),
                )
        q_prep, _, q_tail = direct_obj.partition(" ")
        has_q_prep = bool(q_tail) and ctx.reg.word_in_category(q_prep, "preposition")
        for pr in ctx.store.by_kind(Predication):
            if pr.subject != entity or pr.verb != direct_verb or not pr.dobj:
                continue
            if has_q_prep:
                if pr.dobj != q_tail:
                    continue
                reading = next((r for r in ctx.premises if r.sentence_index == pr.provenance.sentence), None)
                if reading is None or not any(
                    u.sense() == "preposition"
                    and u.features.get("fold", "") == q_prep
                    and any(
                        ob.need == "object" and ob.met and ob.target is not None
                        and ob.target.features.get("lemma", ob.target.features.get("fold", "")) == pr.dobj
                        for ob in u.obligations()
                    )
                    for u in reading.units
                ):
                    continue
            elif pr.dobj != direct_obj:
                continue
            verdict = "yes" if pr.polarity == pol else "no"
            qn = SemanticNode("VerbalQuery", (("entity", entity), ("verb", direct_verb), ("obj", direct_obj)))
            return Answer(
                "verdict", verdict,
                f"predication {pr.subject!r} {pr.verb} {direct_obj} via {pr.provenance.source}",
                AnswerProof(qn, (ProofStep("predication-entailment", qn, (pr,), "stated predication"),)),
            )
    # Stage 9i: reductio ad absurdum, tried only when no stored fact
    # decides the atom. Assume the queried atom each way in a THROWAWAY
    # copy of the store and re-saturate: a hypothesis whose closure
    # COLLIDES (the store quarantines both sides of a same-key
    # disagreement) is refuted, so its negation holds. Soundness rests
    # on every synth being individually sound — the collision then
    # witnesses genuine inconsistency with the premises — and on the
    # synths deliberately built to collide rather than yield
    # (synth/disj-conditional-fire-*'s no-unless note). Reaching this
    # point means the REAL store is collision-free (a premise conflict
    # declines upstream), so any quarantine in the trial is the
    # hypothesis's own. Incompleteness of the closure only ever loses
    # conversions, never adds commitments — monotone-safe. Both
    # hypotheses refuting means the machinery contradicts either way
    # (degenerate premises): commit nothing.
    refutes_true = _hypothesis_refuted(ctx, entity, pred, True)
    refutes_false = _hypothesis_refuted(ctx, entity, pred, False)
    if refutes_true and not refutes_false:
        return Answer(
            "verdict", "no" if pol else "yes",
            f"reductio: assuming {entity!r} {predicate_text(pred)} (+) contradicts the premises",
        )
    if refutes_false and not refutes_true:
        return Answer(
            "verdict", "yes" if pol else "no",
            f"reductio: assuming {entity!r} {predicate_text(pred)} (-) contradicts the premises",
        )
    return Answer("verdict", "undetermined", "no logic fact decides it")


def _hypothesis_refuted(ctx: ConsumerContext, entity: str, pred: str | VerbalPredicate,
                        polarity: bool) -> bool:
    """Admit atom(entity, pred, polarity) into a copy of the store,
    re-saturate, and report whether the closure quarantined anything.
    The trial gets a FRESH log — hypothetical derivation must never leak
    into the real one's accounting."""
    from ..evaluate import ArithmeticLog
    from ..facts import FactStore
    from ..model import Atom, Provenance
    from ..saturate import saturate

    from ..temporal import logic_perspective

    period = logic_perspective(ctx.query.get("evidence_temporal_perspective"), ctx.reg)
    trial = FactStore()
    for f in ctx.store.facts:
        trial.admit(f)
    trial.admit(Atom(
        provenance=Provenance(source="hypothesis/reductio", sentence=-1,
                              temporal_perspective=period),
        entity=entity, pred=pred, polarity=polarity, indef_obj=True,
    ))
    saturate(trial, ctx.reg, ArithmeticLog())
    return bool(trial.quarantined)
