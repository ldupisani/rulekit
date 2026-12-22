"""Select a collection episode and account for every operand of a local projection."""
from __future__ import annotations

from ..answer import (Answer, AnswerAssumption, AnswerProof, ClarificationOption,
                      ClarificationRequest, ProofStep, SemanticNode)
from ..evaluate import evaluate
from ..model import GroupClaim, GroupTotal, Predication, Quantity, Relation
from ..source_coverage import uncovered_units
from ..temporal import logic_perspective
from .stated import decline, select, stated


def _covered(ctx, row, portion, comparison):
    """Only the selected rule matches may cover a conditional or a source.

    In particular another rule consuming an adjunct does not license dropping
    that adjunct. A coordinator can join exactly the two matched clauses.
    """
    for reading in ctx.premises:
        sources = [r.provenance for r in (row, portion, comparison)
                   if r and r.provenance.sentence == reading.sentence_index]
        if not sources:
            if reading.assumption:
                return False
            # An independent assertion about other participants can coexist
            # with the collection. Require an actual read of that assertion.
            facts = [f for f in ctx.store.facts if f.provenance.sentence == reading.sentence_index]
            if not facts:
                return False
            for f in facts:
                if isinstance(f, Predication):
                    content = [u for u in reading.units if u.sense() not in {"article", "punct"}]
                    if (f.subject in row.members or len(content) != 3 or content[0].sense() != "name"
                            or content[2].sense() != "adjective"):
                        return False
                elif isinstance(f, Quantity):
                    if f.entity in row.members or uncovered_units(reading):
                        return False
                elif isinstance(f, (GroupClaim, GroupTotal)) and f.members:
                    if set(f.members).intersection(row.members) or uncovered_units(reading):
                        return False
                else:
                    return False
            continue
        spans = [set(p.footprint) for p in sources]
        units = [u for u in reading.units if u.sense() not in {"article", "punct"}]
        covered = set.union(*spans)
        extra = [i for i, u in enumerate(units) if u.uid not in covered]
        if not extra and len(spans) == 1:
            continue
        if len(extra) != 1 or len(spans) != 2 or not portion or not comparison:
            return False
        i = extra[0]
        if (not 0 < i < len(units) - 1
                or not ctx.reg.unit_in_category(units[i], "holder_list_conjunction")
                or not all(u.uid in portion.provenance.footprint for u in units[:i])
                or not all(u.uid in comparison.provenance.footprint for u in units[i+1:])):
            return False
    return True


def _comparison(ctx, row):
    candidates = [r for r in ctx.store.by_kind(Relation)
                  if r.measure == row.measure and r.verb == row.verb
                  and {r.subject, r.standard} == set(row.members)
                  and not (r.provenance.scope or r.provenance.standard_scope or r.provenance.modal
                           or r.measure_qualifier or r.standard_qualifier or r.subject_ref.described
                           or r.standard_ref.described or r.standard_members)]
    return select(ctx, candidates, "collection-comparison")


def collection_amount(ctx, rows, *, combined, series):
    q = ctx.query
    if (series or not ctx.match or not ctx.question or ctx.store.collisions or ctx.store.quarantined
            or q.get("measure_qualifier") or uncovered_units(ctx.question, ctx.match.consumed)):
        return decline("a collection needs an unrestricted question and consistent evidence")
    verb = q.get("verb")
    roster = q.get("holders") or (q.get("a"), q.get("b"))
    if not combined and ctx.query_reference().described:
        return decline("the collector is qualified")
    roster_rows = [r for r in rows if not r.provenance.assumption
                   and (set(roster) == set(r.members) and len(roster) == len(r.members)
                        if combined else q["entity"] in r.members)]
    candidates = [r for r in roster_rows if isinstance(r, GroupClaim) and r.kind == "collection-result"
                  and verb in (r.verb, r.pred)]
    totals = [r for r in roster_rows if isinstance(r, GroupTotal) and not r.restricted
              and not r.scope and r.provenance.footprint]
    originals = [r for r in totals if r.verb == verb]
    # A separately counted original takes precedence over a possible
    # convention. A competing explicit equation still needs reconciliation.
    if originals and candidates and all(
        r.verb == verb and r.completeness in ("", "mixed")
        and r.provenance.retention_scope.origin != "confirmed"
        and not any(f.provenance.retention_scope
                    and f.provenance.retention_scope.antecedent == r.provenance.retention_scope.event
                    for f in rows) for r in candidates
    ):
        candidates = []
    row = select(ctx, [*candidates, *originals], "collection-result")
    if row is None:
        return decline("the question needs a unique collection for these participants")
    link = row.provenance.retention_scope
    scope = row.provenance.group_scope
    portions = [r for r in rows if r.provenance.retention_scope and link
                and r.provenance.retention_scope.antecedent == link.event]
    portion = select(ctx, portions, "retained-portion") if portions else None
    if portions and (not portion or row.completeness):
        return decline("competing statements about the retained portion")
    aux = ctx.match.slots.get("aux")
    if not aux or not ctx.reg.unit_in_category(aux, "do_support_auxiliary"):
        return decline("a collection needs a factual time perspective")
    tense = "past" if ctx.reg.unit_in_category(aux, "past_factual_auxiliary") else "present"
    if not link:
        if row.provenance.temporal_perspective != tense or scope.site:
            return decline("the group total concerns a different time or place")
        if combined:
            if any(p.assumption for p in ctx.premises):
                return decline("the question also supplies a condition")
            return stated(ctx, row, row.value, "joint-total")
        if not ctx.reg.word_in_category(verb, "joint_collection_action"):
            return decline("the group outcome does not state a member's share")
        # Keep the outcome independent. It supplies no operand.
        other = [r for r in totals if r.verb != verb and set(r.members) == set(row.members)
                 and ctx.reg.word_in_category(r.verb, "joint_result_action")]
        other.extend(r for r in roster_rows if isinstance(r, GroupClaim)
                     and r.kind == "collection-result" and r.verb == verb and set(r.members) == set(row.members))
        portion = select(ctx, other, "independent-outcome")
        if not portion:
            return decline("the group has competing totals")
    elif verb == row.pred:
        if (not combined or tense != link.perspective or link.anchor or link.site
                or any(p.assumption for p in ctx.premises)):
            return decline("the outcome establishes only a retained group total")
        node = SemanticNode("retained-total", (("measure", row.measure), ("value", row.value)))
        detail = "The stated amount belongs to the outcome."
        return Answer("number", row.value, detail, AnswerProof(node, (
            ProofStep("inference/retained-total", node, (row,), detail),
        )))
    comparison = None if combined else _comparison(ctx, row)
    if not combined and not comparison:
        return decline("a member's collection needs an independent comparison")
    if not _covered(ctx, row, portion, comparison):
        return decline("the collection or comparison has unresolved restrictions")
    if comparison:
        source = comparison.provenance
        if source.predicate_uid is None:
            return decline("the comparison lacks an identified activity")
        head = ctx.premises[source.sentence].unit(source.predicate_uid)
        if logic_perspective(head.surface, ctx.reg) != tense:
            return decline("the comparison concerns a different time")
    if not link:
        return _split(ctx, row, row.value, comparison, (row,), (), ())
    # A controlled narrative can date an unanchored present episode by
    # the selected past hypothetical comparison. No unrelated verb can do so.
    retrospective = (link.origin == "word-problem" and not portion and comparison
                     and comparison.provenance.assumption and tense == "past"
                     and link.perspective == "present")
    if (scope.site or scope.anchor or link.site or link.anchor
            or (row.provenance.temporal_perspective != tense and not retrospective)):
        return decline("the collection concerns a different time or place")
    if portion and link.origin == "confirmed" and link.selected:
        complete = (portion.completeness == "complete"
                    or portion.completeness == "fraction" and portion.fraction == 1)
        if complete != (link.selected == "complete"):
            return decline("the clarification conflicts with the stated portion")
    if not portion and link.origin == "ordinary":
        prompt = (f"Were the {link.amount_text} taken home exactly what "
                  f"{link.participant_text} {link.action_text}?")
        options = tuple(ClarificationOption(key, label, description,
                        SemanticNode("retention", (("event", link.event), ("scope", key))))
                        for key, label, description in (
                            ("complete", "Yes", "All and only the items collected on this occasion."),
                            ("partial", "Only some", "Give the exact remainder or share to recover the total."),
                            ("unresolved", "Unknown", "Keep the original quantity undetermined."),
                        ))
        return Answer("decline", None, prompt, clarification=ClarificationRequest(
            prompt, options, premise_id=link.id))
    return _project(ctx, row, portion, comparison)


def _project(ctx, row, portion, comparison):
    """Close one population equation without adding facts to the document."""
    bound = portion or row
    link = bound.provenance.retention_scope
    mode = link.selected
    assumptions = ()
    if link.origin == "word-problem":
        mode = "complete"
        assumptions = (AnswerAssumption(
            "full-collection-retained", "The group retained all and only its joint collection.",
            (link.sentence,),
        ),)
    evidence = (row, portion) if portion else (row,)
    if mode == "complete":
        expression, operands = "retained", {}
        detail = "The retained items exhaust this collection."
    elif mode == "exclusion" and bound.offset is not None and bound.offset >= 0:
        expression, operands = "retained + excluded", {"excluded": bound.offset}
        detail = "The retained portion and the stated remainder exhaust this collection."
    elif mode == "fraction" and bound.fraction is not None and 0 < bound.fraction <= 1:
        expression, operands = "retained / share", {"share": bound.fraction}
        detail = "Divide the retained count by its stated share of the collection."
    else:
        return decline("the retained count does not establish the original collection")
    total = evaluate(expression, dict(retained=row.value, **operands), ctx.log, source="collection/" + mode)
    if total < 0 or not total.is_integer() or not row.value.is_integer():
        return decline("the collection must have a nonnegative whole count")
    node = SemanticNode("collected-total", (("measure", row.measure), ("value", total)))
    steps = [ProofStep("inference/collection-" + mode, node, evidence, detail)]
    if not comparison:
        return Answer("number", total, detail, AnswerProof(node, tuple(steps)), assumptions=assumptions)
    return _split(ctx, row, total, comparison, evidence, tuple(steps), assumptions)


def _split(ctx, row, total, comparison, evidence, steps, assumptions):
    from ..facts import FactStore
    from ..synthesizers.relations import _sum_constraint_synth

    whole = GroupTotal(row.provenance, row.measure, total, verb=row.verb, members=row.members)
    trial = FactStore(facts=[whole, comparison])
    values = _sum_constraint_synth(trial, ctx.reg, ctx.log)
    if len(values) != 2 or not all(f.value.is_integer() for f in values):
        return decline("the comparison does not establish whole counts for these collectors")
    value = next(f.value for f in values if f.entity == ctx.query["entity"])
    node = SemanticNode("collected-share", (("entity", ctx.query["entity"]), ("value", value)))
    detail = "Apply the comparison to the original joint collection."
    step = ProofStep("synth/sum-constraint", node, (*evidence, comparison), detail)
    return Answer("number", value, detail, AnswerProof(node, (*steps, step)), assumptions=assumptions)
