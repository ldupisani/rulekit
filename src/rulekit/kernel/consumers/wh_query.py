"""`wh-query` — Direct WH questions (Where / Why) over explicit logic & fold facts."""

from __future__ import annotations

from . import ConsumerContext, consumer


def _original_surface(premises, sentence_index: int, target_fold: str) -> str:
    """Recover the written casing of a proper name / location from its premise."""
    reading = next((r for r in premises if r.sentence_index == sentence_index), None)
    if reading is not None:
        for u in reading.units:
            if u.features.get("fold", u.surface.casefold()) == target_fold:
                return u.surface
    return target_fold.title() if target_fold else target_fold


@consumer("wh-query", time_scoped=True,
    batch_kinds=(),
    fact_kinds=("Atom", "Predication", "Quantity", "VerbalRelation"),
)
def wh_query(ctx: ConsumerContext):
    from ..answer import Answer, AnswerProof, ProofStep, SemanticNode
    from ..model import Atom, Predication, VerbalRelation

    if ctx.store.collisions or ctx.store.quarantined:
        return Answer("decline", None, "conflicting facts prevent answering WH query")

    wh_kind = ctx.query.get("wh_kind", "")
    entity = ctx.query.get("entity", "")
    verb = ctx.query.get("verb", "")

    if wh_kind == "where_participle":
        # "Mary was born in Rome. Where was Mary born?"
        # Matches Atom[logic/historical-origin] ("born in rome").
        prefix = f"{verb} "
        matches: list[tuple[str, int, Atom]] = []
        for atom in ctx.store.by_kind(Atom):
            if atom.entity == entity and atom.polarity and isinstance(atom.pred, str):
                if atom.pred.startswith(prefix):
                    tail = atom.pred[len(prefix):].strip()
                    prep, _, place = tail.partition(" ")
                    if place and ctx.reg.word_in_category(prep, "quantity_location_preposition"):
                        matches.append((place, atom.provenance.sentence, atom))
        unique_places = {m[0] for m in matches}
        if len(unique_places) == 1:
            place, sidx, fact = matches[0]
            written = _original_surface(ctx.premises, sidx, place)
            qn = SemanticNode("wh-query", (("kind", wh_kind), ("entity", entity), ("verb", verb)))
            cn = SemanticNode("location", (("value", written),))
            detail = f"stated location {written!r} for {entity!r} ({verb!r})"
            return Answer("text", written, detail, AnswerProof(qn, (ProofStep("wh-location", cn, (fact,), detail),)))
        return Answer("decline", None, f"no unique stated location for {entity!r} ({verb!r})")

    from ..temporal import finite_source_agrees

    def dated(row):
        return finite_source_agrees(ctx, row, ctx.query.get("evidence_temporal_perspective"))

    if wh_kind == "where_verbal":
        # "Mary lives in Rome. Where does Mary live?"
        # "Mary is a doctor who works in Rome. Where does Mary work?"
        places: dict[str, tuple[int, object]] = {}
        for vr in ctx.store.by_kind(VerbalRelation):
            if (
                vr.entity == entity
                and vr.verb == verb
                and dated(vr)
                and vr.polarity
                and vr.obj
                and vr.prep
                and ctx.reg.word_in_category(vr.prep, "quantity_location_preposition")
            ):
                places[vr.obj] = (vr.provenance.sentence, vr)
        if not places:
            for pred in ctx.store.by_kind(Predication):
                if pred.subject == entity and pred.verb == verb and pred.polarity and pred.dobj and dated(pred):
                    # Verify a spatial location preposition governs pred.dobj in the source sentence.
                    reading = next((r for r in ctx.premises if r.sentence_index == pred.provenance.sentence), None)
                    if reading is None:
                        continue
                    has_loc_prep = any(
                        u.sense() == "preposition"
                        and ctx.reg.word_in_category(u.features.get("fold", ""), "quantity_location_preposition")
                        and any(
                            ob.need == "object" and ob.met and ob.target is not None
                            and ob.target.features.get("lemma", ob.target.features.get("fold", "")) == pred.dobj
                            for ob in u.obligations()
                        )
                        for u in reading.units
                    )
                    if has_loc_prep:
                        places[pred.dobj] = (pred.provenance.sentence, pred)
        if len(places) == 1:
            place, (sidx, fact) = next(iter(places.items()))
            written = _original_surface(ctx.premises, sidx, place)
            qn = SemanticNode("wh-query", (("kind", wh_kind), ("entity", entity), ("verb", verb)))
            cn = SemanticNode("location", (("value", written),))
            detail = f"stated location {written!r} for {entity!r} ({verb!r})"
            return Answer("text", written, detail, AnswerProof(qn, (ProofStep("wh-location", cn, (fact,), detail),)))
        return Answer("decline", None, f"no unique verbal location for {entity!r} ({verb!r})")

    if wh_kind == "why_verbal":
        # "Tom stayed home because it rained. Why did Tom stay home?"
        obj = ctx.query.get("obj", "").strip()
        reasons: dict[str, VerbalRelation] = {}
        for vr in ctx.store.by_kind(VerbalRelation):
            if (
                vr.entity == entity
                and vr.verb == verb
                and dated(vr)
                and vr.polarity
                and vr.prep
                and ctx.reg.word_in_category(vr.prep, "causal_conjunction")
                and vr.role
                and (not obj or vr.obj == obj)
            ):
                reasons[vr.role] = vr
        if len(reasons) == 1:
            reason_text, fact = next(iter(reasons.items()))
            qn = SemanticNode("wh-query", (("kind", wh_kind), ("entity", entity), ("verb", verb)))
            cn = SemanticNode("causal-reason", (("value", reason_text),))
            detail = f"stated causal reason {reason_text!r} for {entity!r} ({verb!r})"
            return Answer("text", reason_text, detail, AnswerProof(qn, (ProofStep("wh-reason", cn, (fact,), detail),)))
        return Answer("decline", None, f"no unique causal reason for {entity!r} ({verb!r})")

    if wh_kind == "whose_property":
        # "Tom has a red car. Whose car is red?" / "Tom's car is red. Whose car is red?"
        from ..model import Quantity

        item = ctx.reg.plural_to_singular.get(ctx.query.get("item", ""), ctx.query.get("item", ""))
        attr = ctx.query.get("attr", "")
        owners: dict[str, tuple[int, object | None]] = {}

        # 1. Logic possession Atom ("have red car")
        target_pred = f"have {attr} {item}"
        for atom in ctx.store.by_kind(Atom):
            if atom.polarity and isinstance(atom.pred, str) and atom.pred == target_pred and atom.entity != "world":
                owners[atom.entity] = (atom.provenance.sentence, atom)

        # 2. Qualified Quantity ("Tom has 1 red car")
        for q in ctx.store.by_kind(Quantity):
            if (
                q.measure == item
                and q.measure_qualifier == attr
                and q.value > 0
                and q.entity != "world"
                and q.entity_ref.resolved
            ):
                owners.setdefault(q.entity, (q.provenance.sentence, q))

        # 3. Possessed copular premise ("Tom's car is red.")
        for reading in ctx.premises:
            has_attr = any(
                u.sense() == "adjective"
                and u.features.get("lemma", u.features.get("fold", "")) == attr
                for u in reading.units
            )
            if not has_attr:
                continue
            for v in reading.units:
                if v.sense() != "verb" or not ctx.reg.word_in_category(v.features.get("fold", ""), "copula"):
                    continue
                if any(
                    u.sense() == "negator"
                    and any(ob.need == "negates" and ob.target is v for ob in u.obligations())
                    for u in reading.units
                ):
                    continue
                subj = next(
                    (ob.target for ob in v.obligations() if ob.need == "subject" and ob.met),
                    None,
                )
                if subj is not None and subj.features.get("lemma") == item:
                    owner_u = subj.features.get("owner_antecedent")
                    if owner_u is not None and owner_u.sense() == "name":
                        owner_key = owner_u.features.get("fold", owner_u.surface.casefold())
                        owners.setdefault(owner_key, (reading.sentence_index, None))

        if len(owners) == 1:
            owner_key, (sidx, fact) = next(iter(owners.items()))
            written = _original_surface(ctx.premises, sidx, owner_key)
            qn = SemanticNode("wh-query", (("kind", wh_kind), ("item", item), ("attr", attr)))
            cn = SemanticNode("owner", (("value", written),))
            detail = f"unique owner {written!r} for {attr!r} {item!r}"
            ev = (fact,) if fact is not None else ()
            return Answer("text", written, detail, AnswerProof(qn, (ProofStep("wh-owner", cn, ev, detail),)))
        return Answer("decline", None, f"no unique owner found for {attr!r} {item!r}")

    return Answer("decline", None, f"unsupported wh_kind {wh_kind!r}")
