"""Select a collection episode and account for every operand of a local projection."""
from __future__ import annotations

from hashlib import sha256

from .. import deixis
from ..answer import (Answer, AnswerAssumption, AnswerProof, ClarificationOption,
                      ClarificationRequest, ProofStep, SemanticNode)
from ..collection_scope import coherent_order, event_match, event_restriction
from ..evaluate import evaluate
from ..model import Atom, GroupClaim, GroupTotal, Predication, Quantity, Relation
from ..source_coverage import uncovered_units
from ..temporal import logic_perspective
from ..temporal_scope import relate
from .stated import decline, select, stated


def _separate_counts(total, result, facts):
    """An explicit original can coexist with a result that asserts no equation."""
    if not (isinstance(total, GroupTotal) and isinstance(result, GroupClaim)
            and result.kind == "collection-result" and result.completeness in ("", "mixed")
            and not total.scope and not total.restricted and total.verb == result.verb
            and total.measure == result.measure and set(total.members) == set(result.members)
            and total.provenance.temporal_perspective == result.provenance.temporal_perspective):
        return False
    link = result.provenance.retention_scope
    scopes = total.provenance.group_scope, result.provenance.group_scope, link
    return (all(s and not (s.site or s.anchor) for s in scopes)
            and link.origin != "confirmed"
            and not any(f.provenance.retention_scope
                        and f.provenance.retention_scope.antecedent == link.event for f in facts))


def _independent(ctx, row, excluded, reading, fact):
    """License only whole independent statements, never a convenient partial match."""
    units = [u for u in reading.units if u.sense() not in {"article", "punct"}]
    if isinstance(fact, (Atom, Predication)):
        return (fact.polarity and not fact.provenance.modal and len(units) == 3 and units[0].sense() == "name"
                and ctx.reg.unit_in_category(units[1], "copula") and units[2].sense() == "adjective")
    if isinstance(fact, Quantity):
        # A simple inventory assertion, with its own subject and object,
        # cannot contribute a comparison operand to a different collection.
        return (not uncovered_units(reading) and not fact.measure_qualifier
                and (fact.entity not in row.members or (
                    len(units) == 3 and ctx.reg.unit_in_category(units[1], "possession_state")
                    and not ctx.reg.category_terms_overlap(fact.measure, row.measure))))
    if not isinstance(fact, (GroupClaim, GroupTotal)) or not fact.members:
        return False
    if not all(u.uid in fact.provenance.footprint for u in units):
        return False
    if isinstance(fact, GroupTotal) and (fact.scope or fact.restricted):
        return False
    if not set(fact.members).intersection(row.members):
        return True
    if (_separate_counts(row, fact, ctx.store.facts)
            or _separate_counts(fact, row, ctx.store.facts)):
        return True
    if link := fact.provenance.retention_scope:
        if link.antecedent:
            return any(r.provenance.retention_scope and r.provenance.retention_scope.event == link.antecedent
                       for r in excluded)
        # Two complete activity frames with distinct goods, not an
        # unbound quantity or a subtype of the selected population.
        return (fact.kind == "collection-result" and link.event
                and not ctx.reg.category_terms_overlap(fact.measure, row.measure))
    # A separately stated original and result may be recalled independently.
    return (isinstance(row, GroupTotal) and isinstance(fact, GroupTotal)
            and fact.verb != row.verb and fact.measure == row.measure and set(fact.members) == set(row.members)
            and all(any(ctx.reg.word_in_category(v, cat) for v in (row.verb, fact.verb))
                    for cat in ("joint_collection_action", "joint_result_action")))


def _covered(ctx, row, portion, comparison, excluded=()):
    """Only the selected rule matches may cover a conditional or a source.

    In particular another rule consuming an adjunct does not license dropping
    that adjunct. A coordinator can join exactly the two matched clauses.
    """
    for reading in ctx.premises:
        if reading.sentence_index in ctx.question.calendar.sentences:
            continue
        sources = [r.provenance for r in (row, portion, comparison, *excluded)
                   if r and r.provenance.sentence == reading.sentence_index]
        if not sources:
            if reading.assumption:
                return False
            facts = [f for f in ctx.store.facts if f.provenance.sentence == reading.sentence_index]
            if not facts or not all(_independent(ctx, row, excluded, reading, f) for f in facts):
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


def _comparison(ctx, row, rivals):
    def bound_here(relation):
        source = relation.provenance
        if not source.scope and not source.standard_scope:
            # An independent assertion needs its own unique antecedent.
            return not rivals
        if not source.scope or source.scope != source.standard_scope:
            return False
        return (event_match(source.scope, row.provenance.group_scope, ctx.reg, ctx.question.calendar)
                and all(event_match(source.scope, other.provenance.group_scope, ctx.reg, ctx.question.calendar) is False
                        for other in rivals))

    candidates = [r for r in ctx.store.by_kind(Relation)
                  if r.measure == row.measure and r.verb == row.verb
                  and {r.subject, r.standard} == set(row.members)
                  and bound_here(r) and not (r.provenance.modal
                           or r.measure_qualifier or r.standard_qualifier or r.subject_ref.described
                           or r.standard_ref.described or r.standard_members)]
    return select(ctx, candidates, "collection-comparison")


def _event(row, verb):
    return (row.provenance.group_scope if row.verb == verb
            else row.provenance.retention_scope)


def _event_answer(row, event, field):
    value = {"place": event.site, "time": event.anchor, "retained-total": row.value}[field]
    if value is None or value == "":
        return decline("the identified event lacks the requested evidence")
    node = SemanticNode(field, (("event", event.event), ("measure", row.measure), ("value", value)))
    detail = f"Stated {field} for {event.activity} in sentence {event.sentence + 1}."
    return Answer("number" if field == "retained-total" else "text", value, detail,
                  AnswerProof(node, (ProofStep("inference/" + field, node, (row,), detail),)))


def _clarify(choice, prompt):
    labels = {"other-day": "Another day", "separate": "Separate counts",
              "repeated": "The same count reported twice", "unresolved": "Leave unresolved"}
    options = tuple(ClarificationOption(
        key, labels.get(key, key.capitalize()), prompt,
        SemanticNode(choice.dimension, (("reading", choice.id), ("choice", key))),
    ) for key in (*choice.options, "unresolved"))
    return Answer("decline", None, prompt, clarification=ClarificationRequest(
        prompt, options, premise_id=choice.id))


def _reports(ctx, rows):
    """Only whole readings of the two retained counts can support this choice."""
    if (len(rows) != 2 or not ctx.query.get("holders") or ctx.query.get("field")
            or not all(r.pred == ctx.query["verb"] for r in rows)
            or not _covered(ctx, rows[0], None, None, rows[1:])):
        return None, False
    first, second = (r.provenance.retention_scope for r in rows)
    if not first.temporal or not second.temporal:
        return None, False
    if second.reports and second.reports.previous == first.event:
        return second.reports, second.reports.selected == "separate"
    # Distinct daily occurrences can still contain the same physical object.
    times = (first.temporal, second.temporal)
    known = all(t.day_offset(ctx.reg, ctx.question.calendar) is not None for t in times)
    return None, known and relate(*times, ctx.reg, ctx.question.calendar).excludes


def _options(ctx, rows, *, reference=None):
    """A premise reference can survive a new question. A question selection cannot."""
    keys = tuple(r.provenance.retention_scope.id for r in rows)
    context = (keys, ctx.question.text, tuple(p.text for p in ctx.premises), ctx.question.calendar,
               tuple((r.provenance.group_scope.temporal, r.provenance.retention_scope.temporal,
                      r.provenance.retention_scope.reports) for r in rows))
    prefix = "event-" + sha256(repr(context).encode()).hexdigest() + "-"
    options = []
    for row in rows:
        link = row.provenance.retention_scope
        key = link.event if reference else prefix + link.event
        coordinates = [" ".join(filter(None, (e.site_relation, e.site, e.anchor)))
                       for e in (row.provenance.group_scope, link)]
        label = " · ".join(filter(None, (f"Sentence {link.sentence + 1}", *coordinates)))
        options.append(ClarificationOption(
            key, label, ctx.premises[link.sentence].text,
            SemanticNode("collection-event", (("source", link.source_event), ("outcome", link.event))),
        ))
    if not reference and _reports(ctx, rows)[1]:
        options.append(ClarificationOption(
            prefix + "sum", "Sum the two reported counts",
            "Count an item again if it occurs in both reports.",
            SemanticNode("sum-event-counts", (("measure", rows[0].measure),)),
        ))
    options.append(ClarificationOption(
        "unresolved" if reference else prefix + "unresolved", "Leave unresolved",
        "Keep the event unspecified.", SemanticNode("unresolved", ()),
    ))
    return tuple(options)


def _choose_event(ctx, rows, *, reference=None):
    if reference:
        prompt = f"Which collection does sentence {reference.sentence + 1} refer to?"
    else:
        prompt = "Which collection does this question refer to?"
    options = _options(ctx, rows, reference=reference)
    choice = None if reference else next((o for o in options if o.id == ctx.interpretation), None)
    request = ClarificationRequest(prompt, options, selected=choice.id if choice else None,
                                   premise_id=reference.id if reference else None)
    if not choice or choice.query.kind == "unresolved":
        return Answer("decline", None, prompt, clarification=request)
    if choice.query.kind == "sum-event-counts":
        total = evaluate("a + b", dict(a=rows[0].value, b=rows[1].value), ctx.log,
                         source="collection/sum-event-counts")
        detail = "Sum of separate counts. An item may occur in both reports."
        node = SemanticNode("sum-event-counts", (("value", total), ("measure", rows[0].measure)))
        step = ProofStep("inference/sum-event-counts", node, tuple(rows), detail)
        return Answer("number", total, detail, AnswerProof(node, (step,)), clarification=request)
    return rows[options.index(choice)], request


def collection_amount(ctx, rows, *, combined, series):
    q = ctx.query
    if (series or not ctx.match or not ctx.question
            or ctx.store.collisions or ctx.store.quarantined
            or q.get("measure_qualifier") or uncovered_units(ctx.question, ctx.match.consumed)):
        return decline("a collection needs a fully read question and consistent evidence")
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
    if (len(originals) == len(candidates) == 1
            and _separate_counts(originals[0], candidates[0], rows)):
        candidates = []
    aux = ctx.match.slots.get("aux")
    if not aux or not ctx.reg.unit_in_category(aux, "do_support_auxiliary"):
        return decline("a collection needs a factual time perspective")
    tense = "past" if ctx.reg.unit_in_category(aux, "past_factual_auxiliary") else "present"
    request = event_restriction(ctx.match.slots, ctx.reg)
    eligible, excluded = [], []
    pool = (*candidates, *originals)
    for candidate in pool:
        # A later calendar assertion may expose an impossible chronology.
        link = candidate.provenance.retention_scope
        if link and not coherent_order(candidate.provenance.group_scope, link, link.perspective,
                                       ctx.reg, ctx.question.calendar):
            return decline("the reported result conflicts with the time of collection")
        if len(pool) > 1 and candidate.provenance.temporal_perspective != tense:
            excluded.append(candidate)
            continue
        event = _event(candidate, verb)
        match = event_match(request, event, ctx.reg, ctx.question.calendar)
        if match:
            eligible.append(candidate)
        elif match is False:
            excluded.append(candidate)
        else:
            choice = event.time_choice
            if (choice and choice.origin != "confirmed" and request.temporal
                    and request.temporal.day_offset(ctx.reg, ctx.question.calendar) is not None
                    and (not request.site or (request.site.head == event.site
                         and request.marker == event.site_relation))):
                return _clarify(choice, f"Which day does the {choice.anchor} in sentence {choice.sentence + 1} refer to?")
            return decline("an event has insufficient evidence for the requested restriction")

    def meets_restrictions(candidate, _origo):
        return candidate.payload in eligible

    winner = deixis.resolve(
        [deixis.Referent(deixis.DISCOURSE, _event(r, verb).event or r.key(),
                         sentence=r.provenance.sentence, payload=r) for r in pool],
        deixis.Origo(sentence=ctx.question.sentence_index, moment=request.time), deixis.constant,
        filters=(meets_restrictions,), dimension=deixis.DISCOURSE, journal=ctx.log.journal,
        source="ask/collection-result",
    )
    row = winner.payload if winner else None
    selection = None
    if (not row and len(eligible) == 2 and all(isinstance(r, GroupClaim) for r in eligible)
            and "agg" in ctx.match.slots):
        reports, _ = _reports(ctx, eligible)
        if reports:
            if reports.origin != "confirmed":
                return _clarify(reports, "Do these reports describe separate counts?")
            if not reports.selected:
                return decline("the relationship between the reports remains unresolved")
            if reports.selected == "repeated":
                if ctx.interpretation:
                    return decline("the prior question choice is inapplicable to a repeated report")
                node = SemanticNode("repeated-count", (("value", eligible[0].value), ("measure", q["measure"])))
                detail = "The same reported quantity was confirmed twice."
                return Answer("number", eligible[0].value, detail, AnswerProof(node, (
                    ProofStep("inference/repeated-count", node, tuple(eligible), detail),)))
    if (row is None and len(eligible) > 1 and all(r.provenance.retention_scope
            and r.provenance.temporal_perspective == tense for r in eligible)
            and (len({ctx.premises[r.provenance.sentence].text for r in eligible}) == len(eligible)
                 or _reports(ctx, eligible)[1])):
        chosen = _choose_event(ctx, eligible)
        if isinstance(chosen, Answer):
            return chosen
        row, selection = chosen
        excluded.extend(r for r in eligible if r is not row)
    if row is None:
        return decline("the question needs a unique collection for these participants")
    if ctx.interpretation and ctx.interpretation.startswith("event-") and not selection:
        return decline("the event selection no longer applies to this question")
    link = row.provenance.retention_scope
    for r in rows:
        ref = r.provenance.retention_scope and r.provenance.retention_scope.reference
        if ref and link and link.event in ref.options and not ref.selected:
            if ref.origin == "confirmed":
                return decline("the collection reference was left unresolved")
            choices = [c for c in candidates if c.provenance.retention_scope.event in ref.options]
            if len(choices) == len(ref.options):
                return _choose_event(ctx, choices, reference=ref)
            return decline("the retained portion has no unique collection")
    answer = _answer_event(ctx, row, rows, roster_rows, totals, excluded, combined, tense)
    if selection and not answer.clarification:
        answer.clarification = selection
    return answer


def _answer_event(ctx, row, rows, roster_rows, totals, excluded, combined, tense):
    q, verb = ctx.query, ctx.query["verb"]
    link = row.provenance.retention_scope
    scope = row.provenance.group_scope
    portions = [r for r in rows if r.provenance.retention_scope and link
                and r.provenance.retention_scope.antecedent == link.event]
    portion = select(ctx, portions, "retained-portion") if portions else None
    if portions and (not portion or row.completeness):
        return decline("competing statements about the retained portion")
    if q.get("field"):
        if (not link or not combined or tense != link.perspective
                or not _covered(ctx, row, portion, None, excluded)):
            return decline("the event reference is unresolved")
        return _event_answer(row, _event(row, verb), q["field"])
    if not link:
        if row.provenance.temporal_perspective != tense or scope.site:
            return decline("the group total concerns a different time or place")
        if combined:
            if not _covered(ctx, row, portion, None, excluded):
                return decline("the group total has unresolved restrictions")
            return stated(ctx, row, row.value, "joint-total")
        if not ctx.reg.word_in_category(verb, "joint_collection_action"):
            return decline("the group outcome does not state a member's share")
        # Keep the outcome independent. It supplies no operand.
        other = [r for r in totals if r.verb != verb and set(r.members) == set(row.members)
                 and ctx.reg.word_in_category(r.verb, "joint_result_action")]
        other.extend(r for r in roster_rows if _separate_counts(row, r, rows))
        portion = select(ctx, other, "independent-outcome")
        if not portion:
            return decline("the group has competing totals")
    elif verb == row.pred:
        if (not combined or tense != link.perspective
                or not _covered(ctx, row, portion, None, excluded)):
            return decline("the outcome establishes only a retained group total")
        return _event_answer(row, link, "retained-total")
    comparison = None if combined else _comparison(ctx, row, excluded)
    if not combined and not comparison:
        return decline("a member's collection needs an independent comparison")
    if not _covered(ctx, row, portion, comparison, excluded):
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
    restricted = bool(scope.site or scope.anchor or link.site or link.anchor or excluded)
    if row.provenance.temporal_perspective != tense and not (retrospective and not restricted):
        return decline("the collection concerns a different time")
    if not portion and link.origin == "word-problem" and restricted:
        return decline("an event restriction needs explicit conservation evidence")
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
            (link.sentence,), policy="retention_reading",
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
    node = SemanticNode("collected-total", (("event", row.provenance.group_scope.event),
                                             ("measure", row.measure), ("value", total)))
    steps = [ProofStep("inference/collection-" + mode, node, evidence, detail)]
    if not comparison:
        return Answer("number", total, detail, AnswerProof(node, tuple(steps)), assumptions=assumptions)
    return _split(ctx, row, total, comparison, evidence, tuple(steps), assumptions)


def _split(ctx, row, total, comparison, evidence, steps, assumptions):
    from ..synthesizers.relations import split_total

    if (len(row.members) != 2 or comparison.factor == -1
            or set(row.members) != {comparison.subject, comparison.standard}):
        return decline("the equation requires two distinct collectors")
    standard, subject = split_total(total, comparison, ctx.log)
    if not all(v >= 0 and v.is_integer() for v in (standard, subject)):
        return decline("the comparison does not establish whole counts for these collectors")
    value = subject if comparison.subject == ctx.query["entity"] else standard
    node = SemanticNode("collected-share", (("entity", ctx.query["entity"]), ("value", value)))
    detail = "Apply the comparison to the original joint collection."
    step = ProofStep("synth/sum-constraint", node, (*evidence, comparison), detail)
    return Answer("number", value, detail, AnswerProof(node, (*steps, step)), assumptions=assumptions)
