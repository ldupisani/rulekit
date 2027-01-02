"""Ordered entity inventory projections on the filtered quantity store."""

from __future__ import annotations

from ....kernel.answer import Answer
from ....kernel.consumers import ConsumerContext, dispatch_consumer
from ....kernel.evaluate import evaluate
from ....kernel.facts import FactStore
from ....kernel.model import BatchEvidence, Quantity


def _reading_locates_in_container(reading, container: str, reg) -> bool:
    """Whether a premise reading locates its quantity inside `container`."""
    for u in reading.units:
        if u.sense() != "preposition":
            continue
        if not reg.word_in_category(u.features.get("fold", ""), "spatial_location_preposition"):
            continue
        for ob in u.obligations():
            if ob.need == "object" and ob.met and ob.target is not None:
                if ob.target.features.get("lemma") == container:
                    return True
    return False


def empty_container(ctx: ConsumerContext, entity, measure, batches):
    if all(r.kind == "container-zeroed" for r in batches):
        singular_m = ctx.reg.plural_to_singular.get(measure, measure)
        ask_v = ctx.query.get("verb", "have")
        state_ask = ask_v in ("have", "be") or ctx.reg.word_in_category(ask_v, "state")
        matching = [r for r in batches if r.container == entity]
        if not state_ask or len(matching) != 1 or len(batches) != 1:
            return Answer("decline", None, "container zeroing does not match queried container")
        z = matching[0]
        from ....kernel.temporal import PAST, PRESENT, finite_source_agrees, normalize_perspective

        # An indefinite introduces another possible container. A definite
        # reference cannot select among multiple matching prior mentions.
        mentions = [(reading, idx) for reading in ctx.premises
                    for idx, u in enumerate(reading.units)
                    if u.sense() == "noun" and u.features.get("lemma") == z.container]
        copula = ctx.match.slots.get("verb") if ctx.match else None
        place = ctx.match.slots.get("place") if ctx.match else None
        place_index = ctx.question.units.index(place) if place else 0
        if len(mentions) < 2:
            return Answer("decline", None, "container zeroing needs prior contents and no later additions")
        if (not place_index or not ctx.reg.unit_in_category(ctx.question.units[place_index-1], "definite_article")
                or len(mentions) != 2 or mentions[1][0].sentence_index != z.provenance.sentence
                or not mentions[1][1] or not ctx.reg.unit_in_category(
                    mentions[1][0].units[mentions[1][1]-1], "definite_article")
                or not finite_source_agrees(ctx, z, PAST)
                or not copula or normalize_perspective(copula.surface, ctx.reg) != PRESENT
                or ctx.match.slots.get("start_marker")):
            return Answer("decline", None, "container zeroing does not match queried container")
        prior_qs = []
        later_qs = []
        for q in ctx.store.by_kind(Quantity):
            if q.measure != singular_m:
                continue
            located = q.entity == z.container
            if not located and q.entity in (z.entity, "world") and 0 <= q.provenance.sentence < len(ctx.premises):
                located = _reading_locates_in_container(ctx.premises[q.provenance.sentence], z.container, ctx.reg)
            if not located:
                continue
            if ctx.log.narrative_position(q) < ctx.log.narrative_position(z):
                prior_qs.append(q)
            else:
                later_qs.append(q)
        if not prior_qs or later_qs:
            return Answer("decline", None, "container zeroing needs prior contents and no later additions")
        opening_expr = " + ".join(str(q.value) for q in prior_qs)
        opening_total = evaluate(opening_expr, {}, ctx.log, source="container-zeroed-opening")
        zero_val = evaluate(f"{opening_total} - {opening_total}", {}, ctx.log, source="container-zeroed")
        ctx.log.consumed_batch_keys.add(z.key())
        return Answer("number", zero_val, f"container {z.container!r} emptied of {singular_m!r}")
    return None


def scale_holdings(ctx: ConsumerContext, entity, measure, batches):
    if all(r.kind == "multiplicative-holding-scale" for r in batches):
        singular_m = ctx.reg.plural_to_singular.get(measure, measure)
        ask_v = ctx.query.get("verb", "have")
        state_ask = ask_v in ("have", "be") or ctx.reg.word_in_category(ask_v, "state")
        matching = [
            r for r in batches
            if r.entity == entity and r.measure == singular_m
        ]
        if not state_ask or len(matching) != 1 or len(batches) != 1:
            return Answer("decline", None, "multiplicative holding scale requires one matching state holding")
        row = matching[0]
        factor = (
            ctx.reg.attribute_value(row.marker, "scale_factor")
            if row.marker else None
        )
        if factor is None:
            factor = ctx.reg.attribute_value(row.verb, "scale_factor")
        if factor is None:
            verb_lemma = ctx.reg.verb_lemmas.get(row.verb, row.verb)
            factor = ctx.reg.attribute_value(verb_lemma, "scale_factor")
        if factor is None:
            return Answer("decline", None, f"no scale factor declared for {row.marker or row.verb!r}")
        prior_qs = [
            q for q in ctx.store.by_kind(Quantity)
            if q.entity == entity and q.measure == singular_m
            and q.provenance.sentence < row.provenance.sentence
        ]
        later_qs = [
            q for q in ctx.store.by_kind(Quantity)
            if q.entity == entity and q.measure == singular_m
            and q.provenance.sentence >= row.provenance.sentence
        ]
        if not prior_qs or later_qs or not all(q.is_state for q in prior_qs) or len(prior_qs) != 1:
            return Answer("decline", None, "multiplicative holding scale requires one prior opening holding with no conflicting events")
        opening = prior_qs[0]
        if opening.value < 0:
            return Answer("decline", None, "cannot rescale a negative holding")
        if (opening.entity_ref != ctx.query_reference() or row.entity_ref != opening.entity_ref
                or opening.provenance.modal or row.provenance.modal):
            return Answer("decline", None, "the opening and change need the same actual owner")
        if ctx.query.get("start_state") == "true":
            from ....kernel.evidence_selection import stated
            ctx.log.consumed_batch_keys.add(row.key())
            return stated(ctx, opening, opening.value, "opening holding", unit=singular_m)
        from ....kernel.temporal import PRESENT, factual_perspective
        aux = ctx.match.slots.get("aux") if ctx.match else None
        if aux and factual_perspective(aux.surface, ctx.reg) != PRESENT:
            return Answer("decline", None, "identify the opening or the resulting holding")
        scaled = evaluate(f"{opening.value} * {factor}", {}, ctx.log, source="multiplicative-holding-scale")
        ctx.log.consumed_batch_keys.add(row.key())
        return Answer("number", scaled, f"rescaled {entity!r}'s {singular_m!r} ({opening.value} * {factor})")
    # Counted intransitive item loss ("Tom had 10 coupons. 3 coupons expired.")
    return None


def item_loss(ctx: ConsumerContext, entity, measure, batches):
    if all(r.kind == "intransitive-item-loss" for r in batches):
        from dataclasses import replace

        singular_m = ctx.reg.plural_to_singular.get(measure, measure)
        ask_v = ctx.query.get("verb", "have")
        state_ask = ask_v in ("have", "be") or ctx.reg.word_in_category(ask_v, "state")
        holders = {
            q.entity for q in ctx.store.by_kind(Quantity)
            if str(q.measure).split("[", 1)[0] == singular_m
        }
        opening_rows = [
            q for q in ctx.store.by_kind(Quantity)
            if q.entity == entity and q.measure == singular_m and q.is_state
        ]
        if (not state_ask or holders != {entity} or not opening_rows
                or any(r.measure != singular_m or r.provenance.modal
                       or r.provenance.sentence <= opening_rows[0].provenance.sentence
                       for r in batches)):
            return Answer("decline", None, "intransitive item loss requires one unique holder with a prior opening")
        remaining = [
            f for f in ctx.store.facts
            if not (isinstance(f, BatchEvidence) and f.kind == "intransitive-item-loss")
        ]
        converted = [
            Quantity(
                provenance=r.provenance,
                entity=entity,
                measure=r.measure,
                value=r.value,
                verb=r.verb,
                occurrence=-(idx + 1),
                entity_ref=opening_rows[0].entity_ref,
            )
            for idx, r in enumerate(batches)
        ]
        result = dispatch_consumer("single-entity", replace(ctx, store=FactStore(facts=[*remaining, *converted])))
        if result.committed:
            ctx.log.consumed_batch_keys.update(r.key() for r in batches)
        return result
    # Paid flat surcharges/fees/fines/taxes against an opening currency balance
    # ("Tom had 100 dollars. Tom paid a 20 dollar fee. How many dollars does Tom have left?")
    return None


def remainder(ctx: ConsumerContext, entity, measure, batches):
    if ctx.query.get("equal_piece_length") == "true":
        pieces = [
            r for r in batches
            if r.kind == "equal-piece-length" and r.entity == entity
        ]
        if len(pieces) == 1:
            row = pieces[0]
            ctx.log.consumed_batch_keys.add(row.key())
            val = evaluate(f"{row.value}", {}, ctx.log, source="equal-piece-length")
            return Answer("number", val, f"equal length per {entity!r} in {row.measure!r}")
        return Answer("decline", None, "no unique equal piece length found")
    # Remaining-state anchor ("Tom had 10 apples. He still has 4 apples." /
    # "Tom had 10 apples. 4 apples remain.")
    singular_m = ctx.reg.plural_to_singular.get(measure, measure)
    rem_rows = [
        r for r in batches
        if r.kind == "remaining-state"
        and r.measure == singular_m
        and (r.entity == entity or r.entity == "")
    ]
    if len(rem_rows) == 1:
        row = rem_rows[0]
        all_holders = {
            q.entity for q in ctx.store.by_kind(Quantity)
            if q.measure == singular_m and q.is_state
            and q.provenance.sentence < row.provenance.sentence
        }
        if row.entity == "" and all_holders != {entity}:
            return Answer("decline", None, f"unattributed remaining count for {singular_m!r} needs one unique holder")
        ask_v = ctx.query.get("verb", "")
        openings = [
            q for q in ctx.store.by_kind(Quantity)
            if q.entity == entity and q.measure == singular_m and q.is_state
            and q.provenance.sentence < row.provenance.sentence
        ]
        if ctx.reg.word_in_category(ask_v, "lose") and len(openings) == 1:
            if openings[0].value >= row.value:
                ctx.log.consumed_batch_keys.add(row.key())
                diff = evaluate(f"{openings[0].value} - {row.value}", {}, ctx.log, source="remaining-state-loss")
                return Answer("number", diff, f"opening {openings[0].value} minus remaining {row.value}")
            return Answer("decline", None, "remaining balance exceeds opening holding")
        if ctx.reg.word_in_category(ask_v, "state"):
            ctx.log.consumed_batch_keys.add(row.key())
            val = evaluate(f"{row.value}", {}, ctx.log, source="remaining-state")
            return Answer("number", val, f"stated remaining holding of {singular_m!r}")
    # Zero-activity indefinite object ("Tom bought nothing. How many apples did Tom buy?")
    ask_v_zero = ctx.query.get("verb", "")
    zero_rows = [
        r for r in batches
        if r.kind == "zero-action-object" and r.entity == entity and r.verb == ask_v_zero
    ]
    if len(zero_rows) == 1:
        row = zero_rows[0]
        conflicting = [
            q for q in ctx.store.by_kind(Quantity)
            if q.entity == entity and q.verb == ask_v_zero and q.value != 0
        ]
        if conflicting:
            return Answer("decline", None, f"conflicting positive {ask_v_zero!r} events alongside zero-object statement")
        ctx.log.consumed_batch_keys.add(row.key())
        val = evaluate("0", {}, ctx.log, source="zero-action-object")
        return Answer("number", val, f"stated zero {ask_v_zero!r} activity for {entity!r}")
    # Exceptive all-but ("Tom had 10 cookies. He ate all the cookies but 3.")
    except_rows = [
        r for r in batches
        if r.kind == "all-but-remainder" and r.entity == entity and r.measure == singular_m
    ]
    if len(except_rows) == 1:
        row = except_rows[0]
        ask_v = ctx.query.get("verb", "")
        openings = [
            q for q in ctx.store.by_kind(Quantity)
            if q.entity == entity and q.measure == singular_m and q.is_state
            and q.provenance.sentence < row.provenance.sentence
        ]
        if len(openings) == 1 and openings[0].value >= row.value:
            if ask_v == row.verb or ctx.reg.word_in_category(ask_v, "lose"):
                ctx.log.consumed_batch_keys.add(row.key())
                consumed = evaluate(f"{openings[0].value} - {row.value}", {}, ctx.log, source="all-but-consumed")
                return Answer("number", consumed, f"opening {openings[0].value} minus {row.value} excepted")
            if ctx.reg.word_in_category(ask_v, "state"):
                ctx.log.consumed_batch_keys.add(row.key())
                rem = evaluate(f"{row.value}", {}, ctx.log, source="all-but-remainder")
                return Answer("number", rem, f"stated {row.value} remaining after all-but exception")
    # Bare transfer away + kept the rest ("He gave 6 away and kept the rest." /
    # "He spent 4 dollars and saved the rest.")
    kept_rows = [
        r for r in batches
        if r.kind == "away-kept-rest"
        and r.entity == entity
        and (not r.measure or r.measure == singular_m)
    ]
    if len(kept_rows) == 1:
        row = kept_rows[0]
        ask_v = ctx.query.get("verb", "")
        openings = [
            q for q in ctx.store.by_kind(Quantity)
            if q.entity == entity and q.measure == singular_m and q.is_state
            and q.provenance.sentence < row.provenance.sentence
        ]
        if len(openings) == 1 and openings[0].value >= row.value and (
            ctx.reg.word_in_category(ask_v, "retention_verb")
            or ctx.reg.word_in_category(ask_v, "savings_retention_verb")
            or ctx.reg.word_in_category(ask_v, "state")
        ):
            ctx.log.consumed_batch_keys.add(row.key())
            rem = evaluate(f"{openings[0].value} - {row.value}", {}, ctx.log, source="away-kept-rest")
            return Answer("number", rem, f"opening {openings[0].value} minus {row.value} given away")
    # Contrastive remainder ("4 are red and the other marbles are blue.")
    mq = ctx.query.get("measure_qualifier") or ""
    comp_rows = [
        r for r in batches
        if r.kind == "partition-other-complement" and r.measure == singular_m and r.attribute == mq
    ]
    if len(comp_rows) == 1 and mq:
        row = comp_rows[0]
        openings = [
            q for q in ctx.store.by_kind(Quantity)
            if q.entity == entity and q.measure == singular_m and not q.measure_qualifier
        ]
        if len(openings) == 1 and openings[0].value >= row.value:
            ctx.log.consumed_batch_keys.add(row.key())
            rem = evaluate(f"{openings[0].value} - {row.value}", {}, ctx.log, source="partition-other-complement")
            return Answer("number", rem, f"total {openings[0].value} minus {row.value} {row.marker}")
    direct_part_rows = [
        r for r in batches
        if r.kind == "partition-other-complement" and r.measure == singular_m and r.marker == mq
    ]
    if len(direct_part_rows) == 1 and mq:
        row = direct_part_rows[0]
        openings = [
            q for q in ctx.store.by_kind(Quantity)
            if q.entity == entity and q.measure == singular_m and not q.measure_qualifier
        ]
        if len(openings) == 1 and openings[0].value >= row.value:
            ctx.log.consumed_batch_keys.add(row.key())
            val = evaluate(f"{row.value}", {}, ctx.log, source="partition-direct-subset")
            return Answer("number", val, f"stated {row.value} {row.marker} of {entity!r}'s {singular_m!r}")
    return None
