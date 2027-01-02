"""Direct questions over the actor, location and time of an asserted occurrence."""
from __future__ import annotations

from collections import defaultdict

from . import consumer
from .. import deixis
from ..answer import Answer, AnswerProof, ProofStep, SemanticNode
from ..event_evidence import event_id, quantity_events
from ..learn import _clause_negated
from ..model import Atom, BatchEvidence, Before, EventTime, JourneySchedule, LocationEvent, VerbalRelation
from ..temporal import PAST, PRESENT, asserted_in_perspective, normalize_perspective


def _decline(message):
    return Answer("decline", None, message)


def choose_reference(ctx, candidates):
    """Multiple observations of the same answer are supporting evidence, not a tie."""
    field = ctx.query["field"]
    dim = {"actor": deixis.PERSON, "time": deixis.TIME, "place": deixis.PLACE,
           "period": deixis.DISCOURSE, "text": deixis.DISCOURSE}[field]
    pool = defaultdict(list)
    for key, evidence in candidates:
        if key:
            pool[key].extend(evidence)
    if ctx.query.get("candidates"):
        rows = [{"entity": name, "status": "supported" if name in pool else "unknown"}
                for name in ctx.query["candidates"]]
        query = SemanticNode("event-witnesses", (("verb", ctx.query["verb"]),))
        steps = tuple(ProofStep("observed-event", SemanticNode("witness", (("actor", actor),)),
                                tuple(evidence)) for actor, evidence in pool.items())
        return Answer("witnesses", rows, "only direct observations establish the requested event",
                      AnswerProof(query, steps)) if steps else _decline("no matching observed event")
    refs = [deixis.Referent(dim, k, sentence=facts[0].provenance.sentence)
            for k, facts in pool.items()]
    winner = deixis.resolve(refs, deixis.Origo(sentence=ctx.question.sentence_index),
                            deixis.constant, dimension=dim, journal=ctx.log.journal,
                            source="ask/event-reference")
    if not winner:
        return _decline("the question needs one uniquely supported event reference")
    query = SemanticNode("event-reference", (("field", field),))
    conclusion = SemanticNode("reference", ((field, winner.key),))
    support = tuple(pool[winner.key])
    step = ProofStep("select-event-reference", conclusion, support)
    return Answer("text", winner.key, "select the requested reference from the matching event",
                  proof=AnswerProof(query, (step,)))


def _asserted_past(ctx, category):
    return {event_id(r.sentence_index, u.uid)
            for r in ctx.premises for u in r.units
            if u.sense() == "verb" and ctx.reg.word_in_category(u.features["fold"], category)
            and not _clause_negated(r, u, ctx.reg)}


def _counted(ctx):
    q = ctx.query
    answers = []
    past = _asserted_past(ctx, "past_tense_clause_verb")
    rows = quantity_events(ctx.premises, ctx.store)
    for row in rows:
        f = row.quantity
        if (f.entity, f.verb, f.measure) != (q["actor"], q["verb"], q["measure"]):
            continue
        if "amount" in q and f.value != float(q["amount"]):
            continue
        if f.provenance.assumption or f.measure_qualifier or row.predicate not in past:
            return _decline("the event must identify a literal, unqualified count")
        if q.get("day") and row.moments != {q["day"]}:
            if len(row.moments) != 1:
                return _decline("a candidate activity has no unique day")
            continue
        if any(t.offset > 0 for t in row.times):
            return _decline("a past event cannot be located on a future day")
        siblings = [other for other in rows if other.quantity.event_position == f.event_position]
        if len(siblings) > 1 and all(r.times or r.relations for r in siblings):
            # Only structurally verified parallel objects have an anchor
            # on every segment. Leave all other conjunctions to the guard.
            sentence = f.provenance.sentence
            links = {u.uid for reading in ctx.premises if reading.sentence_index == sentence
                     for u in reading.units if u.sense() == "conjunction"
                     and ctx.reg.word_in_category(u.features["fold"], "holder_list_conjunction")}
            if len(links) == len(siblings) - 1 and any(r.quantity.segment for r in siblings):
                ctx.log.event_links[sentence] = links
        if q["field"] == "time":
            if len(row.moments) != 1:
                return _decline("a candidate activity has no unique date")
            label = next(iter(row.moments))
            if q.get("period") == "day" and not any(ctx.reg.word_in_category(label, cat)
                    for cat in ("named_weekday", "day_deictic_marker")):
                return _decline("the date does not identify a day")
            if q.get("period") == "month" and not ctx.reg.word_in_category(label, "named_month"):
                return _decline("the date does not identify a month")
            answers.append((label, (f, *row.times)))
        else:
            sites = [r for r in row.relations if r.role == "spatial-location"
                     and r.polarity and not r.indef_obj]
            if len(sites) != 1:
                return _decline("a candidate activity has no unique site")
            answers.append((sites[0].obj, (f, *sites, *row.times)))
    return choose_reference(ctx, answers)


def _locations(ctx):
    q = ctx.query
    times = {e.event: e for e in ctx.store.by_kind(EventTime)}
    verbs = {event_id(r.sentence_index, u.uid): u
             for r in ctx.premises for u in r.units if u.sense() == "verb"}
    answers = []
    for f in ctx.store.by_kind(Atom):
        group = f.provenance.group_scope
        if (group and group.kind == "location" and group.selected == "distributive"
                and group.site and f.entity == q["actor"] and f.polarity and not f.provenance.assumption
                and group.anchor == q.get("day", "") and f.provenance.temporal_perspective ==
                normalize_perspective(q["tense"], ctx.reg)):
            answers.append((group.site, (f,)))
    for f in ctx.store.by_kind(LocationEvent):
        if f.entity != q["actor"] or f.provenance.assumption:
            continue
        t = times.get(f.event)
        if q.get("day"):
            if not t or t.marker != q["day"]:
                continue
        elif t:
            continue
        v = verbs.get(f.event)
        perspective = normalize_perspective(q["tense"], ctx.reg)
        if f.effect == "initiates" and t:
            if (t.offset < 0 and perspective == PAST) or (t.offset == 0 and perspective == PRESENT):
                answers.append((f.place, (f, t)))
            continue
        if not v or normalize_perspective(v.surface, ctx.reg) != perspective:
            continue
        if f.effect == "not-holds":
            return _decline("a negative location observation cannot establish a unique position")
        if f.effect == "holds":
            answers.append((f.place, (f, t) if t else (f,)))
    return choose_reference(ctx, answers)


def _motion(ctx):
    q = ctx.query
    times = {t.event: t for t in ctx.store.by_kind(EventTime)}
    sites = defaultdict(list)
    for rel in ctx.store.by_kind(VerbalRelation):
        if rel.event and rel.role.startswith("spatial-"):
            sites[rel.event].append(rel)
    events = {}
    past = _asserted_past(ctx, "spatial_lookup_past")
    for e in (*times.values(), *(r for group in sites.values() for r in group)):
        if e.provenance.assumption or e.event not in past:
            continue
        if e.verb != q["verb"] or (q.get("actor") and e.entity != q["actor"]):
            continue
        if q.get("candidates") and e.entity not in q["candidates"]:
            continue
        rels = sites[e.event]
        if any(not r.polarity or r.indef_obj for r in rels):
            continue
        matching = [r for r in rels if (not q.get("prep") or r.prep == q["prep"])
                    and (not q.get("place") or r.obj == q["place"])]
        if (q.get("prep") or q.get("place")) and not matching:
            continue
        t = times.get(e.event)
        if q.get("day") and (not t or t.marker != q["day"]):
            continue
        if t and t.offset > 0:
            continue
        events[e.event] = (e.entity, t, matching)

    ordered = {}
    if q.get("order"):
        anchors = [event for event, (actor, _, _) in events.items() if actor == q["reference"]]
        if len(anchors) != 1:
            return _decline("the ordering reference must identify one occurrence")
        anchor = anchors[0]
        earlier = ctx.reg.word_in_category(q["order"], "temporal_before_preposition")
        for edge in ctx.store.by_kind(Before):
            key, ref = (edge.earlier, edge.later) if earlier else (edge.later, edge.earlier)
            if ref == anchor:
                ordered[key] = edge
    answers = []
    for event, (actor, time, matching) in events.items():
        evidence = list(matching)
        if time:
            evidence.append(time)
        if q.get("order"):
            if event not in ordered:
                continue
            evidence.extend([ordered[event], *events[anchor][2]])
            if events[anchor][1]:
                evidence.append(events[anchor][1])
        if q["field"] == "actor":
            answers.append((actor, evidence))
        elif q["field"] == "time" and time:
            answers.append((time.marker, evidence))
        elif q["field"] == "place" and matching:
            answers.extend((r.obj, evidence) for r in matching)
        else:
            return _decline("the requested detail is missing from a compatible event")
    return choose_reference(ctx, answers)


def _participants(ctx):
    """Return a coordinated subject only when one assertion names the whole group."""
    from ..temporal import logic_perspective
    from ..learn import _lemma

    q = ctx.query
    tense = logic_perspective(q["tense"], ctx.reg)
    rows = [r for r in ctx.store.by_kind(VerbalRelation)
            if (r.verb, r.prep, r.obj) == (q["verb"], q["relation"], q["site"])
            and asserted_in_perspective(r, ctx.store, tense, ctx.reg)]
    if (not rows or ctx.store.collisions or any(not r.polarity or r.provenance.modal for r in rows)
            or len({r.provenance.sentence for r in rows}) != 1):
        return _decline("the activity needs one asserted set of participants")
    from ..patterns import definite_tails
    reading = ctx.premises[rows[0].provenance.sentence]
    if q["site"] not in definite_tails(tuple(reading.units), reading, ctx.reg):
        return _decline("the activity must identify the definite location")
    if len(rows) == 1:
        return choose_reference(ctx, [(rows[0].entity, rows)])
    left, link, right = reading.units[:3]
    if (len(rows) != 2 or not ctx.reg.unit_in_category(link, "holder_list_conjunction")
            or {_lemma(left), _lemma(right)} != {r.entity for r in rows}):
        return _decline("the participants must be the coordinated subject")
    return choose_reference(ctx, [(" ".join(_lemma(u) for u in (left, link, right)), rows)])


def _role_projection(ctx, tense):
    from ..membership import asserted_memberships
    q = ctx.query
    results = []
    for f in ctx.store.by_kind(Atom):
        if (not f.role or f.indef_obj or f.provenance.modal
                or not asserted_in_perspective(f, ctx.store, tense, ctx.reg)
                or (f.site, f.site_relation) != (q["site"], q["relation"])
                or q.get("area") and f.area != q["area"]
                or q.get("actor") and f.entity != q["actor"]
                or q.get("role") and f.role != q["role"]):
            continue
        if (not f.polarity or ctx.store.collisions
                or any(not m.polarity for m in asserted_memberships(
                    ctx.store, ctx.reg, f.entity, f.role, tense))):
            return _decline("the role has conflicting evidence")
        results.append((f.entity if q["mode"] == "role-holder" else f.role, (f,)))
    answer = choose_reference(ctx, results)
    if answer.committed and q["mode"] == "role-verdict":
        return Answer("verdict", "yes", "The stated role matches the location", answer.proof)
    return answer


def _situated(ctx):
    q = ctx.query
    results = []
    tense = normalize_perspective(q["tense"], ctx.reg)
    if "relation" in q:
        return _role_projection(ctx, tense)
    if q["mode"] == "role-site" and any(
            not f.role and f.entity == q["actor"] and f.pred == q["role"]
            and asserted_in_perspective(f, ctx.store, tense, ctx.reg)
            for f in ctx.store.by_kind(Atom)):
        return _decline("a separate role assertion has no resolved site")
    for f in ctx.store.facts:
        if f.provenance.assumption:
            continue
        if q["mode"] in {"role-area", "role-site"}:
            if (not isinstance(f, Atom) or (f.entity, f.role) != (q["actor"], q["role"])
                    or not asserted_in_perspective(f, ctx.store, tense, ctx.reg)):
                continue
            if q["mode"] == "role-site":
                if not f.polarity or not f.site or ctx.store.collisions:
                    return _decline("the role needs one positive, located assertion")
                # The pack supplies the complete location, including its area preposition.
                site = str(f.pred).removeprefix(f"{f.role} {f.site_relation} ")
                if site == f.pred:
                    return _decline("the role location has no complete description")
                results.append((site, (f,)))
                continue
            if not f.polarity or f.site != q["site"]:
                continue
            if not ctx.reg.word_in_category(f.area, "named_city"):
                return _decline("the role site has no identified city")
            results.append((f.area, (f,)))
            continue
        if (not isinstance(f, BatchEvidence) or f.kind != "capacity-attendance-plan"
                or f.container != q["measure"] or f.placement != q["verb"]):
            continue
        if not f.site:
            return _decline("the placement has no stated location")
        perspectives = {normalize_perspective(u.surface, ctx.reg)
                        for r in ctx.premises if r.sentence_index == f.provenance.sentence
                        for u in r.units if ctx.reg.word_in_category(u.features["fold"], "copula")}
        if perspectives == {tense}:
            results.append((f.site, (f,)))
    return choose_reference(ctx, results)


@consumer("event-reference")
def consume(ctx):
    if ctx.store.quarantined or any(r.unknown_words() for r in (*ctx.premises, ctx.question)):
        return _decline("the event reference requires a complete reading")
    if any(u.uid not in ctx.match.consumed and u.sense() not in {"article", "punct"}
           for u in ctx.question.units):
        return _decline("the event question contains an unread restriction")
    if ctx.query["mode"] == "verbal-actors":
        return _participants(ctx)
    if ctx.query["mode"] in {"placement", "role-area", "role-site", "role-verdict", "role-holder", "site-role"}:
        return _situated(ctx)
    if ctx.query["mode"] == "schedule":
        return choose_reference(ctx, ((s.destination, (s,)) for s in ctx.store.by_kind(JourneySchedule)
            if s.entity == ctx.query["actor"] and s.mode == ctx.query["verb"] and not s.provenance.assumption))
    return {"motion": _motion, "counted": _counted, "state": _locations}[ctx.query["mode"]](ctx)
