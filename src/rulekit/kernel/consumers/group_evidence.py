"""Read a group claim only in its licensed participant scope."""
from __future__ import annotations

from ..answer import Answer, AnswerProof, ProofStep, SemanticNode
from ..evaluate import evaluate
from . import consumer
from ..model import Atom, BatchEvidence, GroupClaim, GroupTotal, Quantity, Relation
from .stated import decline, unscoped


@consumer("collection-event", applicable=lambda store: any(
    f.provenance.retention_scope for f in store.by_kind(GroupClaim)
),
    batch_kinds=(),
    fact_kinds=("AllocationRatio", "Atom", "GroupClaim", "GroupTotal", "Predication", "Quantity", "Relation"),
)
def collection_event(ctx):
    """Restrict before any general quantity fold or document-wide time filter."""
    return group_amount(ctx, combined="holders" in ctx.query) or decline("no matching group event")


def resolve_holders(ctx):
    """A sum and its denominator must use the very same selected roster."""
    from dataclasses import replace
    from ..assumptions import alternatives
    if not ctx.question or ctx.query.get("a") or ctx.query.get("holders"):
        return ctx, None
    units = ctx.question.units
    if ctx.ask and ctx.match and ctx.ask.resolves.get("require_discourse_group"):
        # Bind only the declared subject. A bare total has no antecedent
        # requirement and an unrelated pronoun cannot supply its roster.
        from ..patterns import _TEMPLATE
        subject = _TEMPLATE.fullmatch(ctx.ask.resolves["require_discourse_group"])
        if subject:
            unit = ctx.match.slots.get(subject.group(1))
            units = (unit,) if unit else ()
    for unit in units:
        candidates = unit.features.get("referent_group_candidates")
        if candidates:
            request = alternatives(ctx, "Which holders does the pronoun include?", [
                ("personal-group", "People only", ", ".join(candidates[0])),
                ("whole-group", "All holders", ", ".join(candidates[1])),
            ])
            if not request.selected:
                return Answer("decline", None, request.prompt, clarification=request), None
            index = next(i for i, option in enumerate(request.options) if option.id == request.selected)
            return replace(ctx, query={**ctx.query, "holders": list(candidates[index])}), request
        if unit.features.get("referent_group"):
            return replace(ctx, query={**ctx.query, "holders": list(unit.features["referent_group"])}), None
    return ctx, None


def group_amount(ctx, *, combined=False, series=False):
    """An exact roster is a total's subject. A member needs independent authority."""
    q = ctx.query
    rows = [r for r in ctx.store.facts
            if isinstance(r, (GroupTotal, GroupClaim, BatchEvidence))
            and r.provenance.group_scope and r.members and r.measure == q["measure"]]
    if not rows:
        return None
    if any(isinstance(row, GroupTotal) and row.restricted for row in rows):
        return decline("the group amount has an unresolved restriction")
    from . import projection_applies
    if projection_applies("single-entity", "shared-lot", ctx.store):
        return None
    if (any(row.provenance.retention_scope for row in rows)
            or (any(isinstance(r, GroupTotal) and ctx.reg.word_in_category(r.verb, "joint_collection_action")
                    for r in rows)
                and any(isinstance(r, GroupTotal) and ctx.reg.word_in_category(r.verb, "joint_result_action")
                        for r in rows))):
        from .collection import collection_amount
        return collection_amount(ctx, rows, combined=combined, series=series)
    if q.get("consumer") == "collection-event":
        return decline("no collection evidence for these goods")
    if not (combined or series) and all(isinstance(r, GroupTotal) or (
            r.provenance.group_scope.selected == "collective" and not r.provenance.group_scope.allocation
    ) for r in rows) and any(
        r.measure == q["measure"] and r.entity == q["entity"] for r in ctx.store.by_kind(Quantity)
    ):
        # A comparison or independent statement can establish a member's value.
        return None
    if len(rows) != 1:
        return decline("group amount needs a unique assertion")
    row = rows[0]
    if unscoped(ctx):
        return decline("the group assertion has unresolved restrictions")
    scope = row.provenance.group_scope
    if not scope.selected:
        return decline("the premise does not say whether the quantity is joint or per member")
    if (scope.selected == "distributive" or scope.allocation) and any(
        r.measure == row.measure and {r.subject, r.standard} == set(scope.members)
        and (r.factor != 1 or r.offset != 0) for r in ctx.store.by_kind(Relation)
    ):
        return decline("the comparison needs independent reconciliation with the stated shares")
    if any(r.measure == row.measure and r.entity in row.members
           and r.provenance.source != "synth/sum-constraint" for r in ctx.store.by_kind(Quantity)):
        return decline("individual and group amounts may overlap")
    if combined or series:
        roster = q.get("holders") or (q.get("a"), q.get("b"))
        if roster == (None, None) and q.get("holder_count"):
            groups = {frozenset(g.members) for f in ctx.store.facts
                      if (g := f.provenance.group_scope) and g.members}
            if len(groups) == 1:
                roster = scope.members
        if (len(roster) != scope.cardinality or set(roster) != set(scope.members)
                or q.get("holder_count") and float(q["holder_count"]) != scope.cardinality):
            return decline("the question must identify that same group")
    elif q["entity"] not in scope.members or ctx.query_reference().described:
        return decline("the subject is not a member of that group")
    if q.get("measure_qualifier", "") != getattr(row, "attribute", ""):
        return decline("the group amount has a different description")
    aux = ctx.match.slots.get("aux")
    if aux:
        form = aux.features["fold"]
        if not ctx.reg.word_in_category(form, "do_support_auxiliary"):
            return decline("the group amount requires a factual question")
        tense = "past" if ctx.reg.word_in_category(form, "past_factual_auxiliary") else "present"
        if row.provenance.temporal_perspective not in (None, tense):
            return decline("the group amount concerns a different time")
    verb = q.get("verb", "")
    if scope.allocation == "equal" and not combined:
        if not ctx.reg.word_in_category(verb, "receive"):
            return decline("equal division establishes only the recipient share")
        expression, rule = "amount / count", "equal-allocation"
    elif verb != row.verb:
        return decline("the group amount concerns a different activity")
    elif scope.selected == "distributive":
        if combined and not ctx.reg.word_in_category(row.measure, "additive_stock_item"):
            return decline("per-member ownership does not establish distinct inventory")
        expression, rule = ("amount * count", "sum-member-counts") if combined else ("amount", "each-member")
    elif combined:
        expression, rule = "amount", "joint-total"
    else:
        from ..model import AllocationRatio
        from ..evidence_selection import Selection
        ratios = list(ctx.store.by_kind(AllocationRatio))
        if (len(ratios) != 1 or len(ctx.store.facts) != 2 or not aux or tense != "present"
                or not isinstance(row, GroupTotal) or scope.selected != "collective"):
            return decline("a group total does not state a member's share")
        ratio, = ratios
        if (not ratio.holding or ratio.source or ratio.group_size != 2 or ratio.first == ratio.second
                or {ratio.first, ratio.second} != set(scope.members) or ratio.resource != row.measure
                or min(ratio.numerator, ratio.denominator) <= 0 or row.value < 0):
            return decline("the joint amount and ratio need exactly the same resource and holders")
        part = ratio.numerator if q["entity"] == ratio.first else ratio.denominator
        share = evaluate("amount * part / (a + b)", dict(amount=row.value, part=part,
                         a=ratio.numerator, b=ratio.denominator), ctx.log, source="ratio-allocation")
        if not float(share).is_integer():
            return decline("the ratio must allocate whole items")
        ctx.log.consumed_allocation_ratio_keys.add(ratio.key())
        return Selection(row, (row, ratio)).project(
            ctx, "ratio-allocation", share, "Divide the joint holding in the stated ratio", unit=row.measure)
    value = evaluate(expression, dict(amount=row.value, count=scope.cardinality), ctx.log, source=rule)
    if rule == "equal-allocation" and not float(value).is_integer() and not any(
        ctx.reg.word_in_category(row.measure, category)
        for category in ("divisible_food_whole", "divisible_material_whole", "currency")
    ):
        return decline("no fractional allocation is licensed for that item")
    if isinstance(row, BatchEvidence):
        ctx.log.consumed_batch_keys.add(row.key())
    node = SemanticNode("group-amount", (("measure", row.measure), ("value", value),
                                         ("members", scope.cardinality), ("distribution", scope.selected)))
    detail = f"{rule} over {scope.members} from sentence {scope.sentence + 1}"
    proof = AnswerProof(node, (ProofStep("inference/" + rule, node, (row,), detail),))
    if series:
        values = [{"entity": name, "measure": row.measure, "value": value} for name in roster]
        return Answer("series", values, detail, proof)
    return Answer("number", value, detail, proof)


def _echo(node, facts, role):
    return Answer("verdict", "yes", role, AnswerProof(node, (
        ProofStep("inference/group-evidence", node, tuple(facts), role),
    )))


def class_group_echo(ctx, node, quantifier, cls, pred, polarity):
    """Restating a collective proposition does not require an individual witness."""
    for row in ctx.store.by_kind(GroupClaim):
        if (row.quantifier == quantifier and row.cls == cls and row.pred == pred
                and row.polarity == polarity):
            return _echo(node, [row], "the same class, participation and predicate are stated")
    return None


def member_echo(ctx, entity, pred):
    """A two-party reciprocal or a distributed action, with no predicate weakening."""
    from ..patterns import SKIPPABLE_SENSES, _lemma_of, _unit_in_category

    span = ctx.match.slots.get("pred", ())
    parts = [u for u in span if u.sense() not in SKIPPABLE_SENSES] if isinstance(span, tuple) else []
    for row in ctx.store.by_kind(GroupClaim):
        if entity not in row.members or not row.polarity:
            continue
        scope = row.provenance.group_scope
        if row.kind == "reciprocal" and len(row.members) == 2 and len(parts) == 3:
            role, link, other = parts
            if not (_unit_in_category(link, "partitive", ctx.reg) and other.sense() == "name"
                    and _lemma_of(role) == row.pred and {entity, _lemma_of(other)} == set(row.members)):
                continue
        elif row.kind == "activity" and scope.selected == "distributive":
            phrase = " ".join(filter(None, (row.verb, row.pred, scope.site_relation, scope.site, scope.anchor)))
            if pred != phrase:
                continue
        else:
            continue
        node = SemanticNode("Member", (("entity", entity), ("pred", pred)))
        return _echo(node, [row], "the stated participant scope licenses this member")
    return None


@consumer("group-verdict", time_scoped=True, batch_kinds=(), fact_kinds=("Atom", "GroupClaim"))
def group_verdict(ctx):
    """Only the same roster can repeat the assertion. No unique subgroup is implied."""
    from ..patterns import field_definite_common, _unit_in_category
    q = ctx.query
    article = ctx.match.slots.get("article")
    definite = (article and _unit_in_category(article, "definite_article", ctx.reg)
                or field_definite_common(ctx.ask, "pred", ctx.match, ctx.question, ctx.reg))
    members, pred = q["members"], q["pred"]
    roster = set(members)
    node = SemanticNode("Group", (("members", ", ".join(members)), ("pred", pred),
                                  ("distribution", q.get("distribution", ""))))
    if unscoped(ctx) or len(roster) != len(members):
        return decline("the group assertion has unresolved restrictions")
    evidence = []
    for row in ctx.store.facts:
        scope = row.provenance.group_scope
        if not scope or set(scope.members) != roster or getattr(row, "pred", None) != pred:
            continue
        if definite and getattr(row, "indef_obj", False):
            continue
        if q.get("verb"):
            if not isinstance(row, GroupClaim) or row.kind != "activity" or row.verb != q["verb"]:
                continue
            if scope.selected != q["distribution"]:
                continue
            if any(q.get(k) and q[k] != getattr(scope, k) for k in ("site", "site_relation", "anchor")):
                continue
        elif isinstance(row, Atom):
            if row.entity in roster and row.polarity:
                evidence.append(row)
            continue
        elif not isinstance(row, GroupClaim) or row.kind not in ("identity", "reciprocal", "joint"):
            continue
        if row.polarity:
            return _echo(node, [row], "the same group bears the stated predicate")
    if {f.entity for f in evidence} == roster:
        return _echo(node, evidence, "each named member bears the stated property")
    return Answer("verdict", "undetermined", "no assertion establishes that group reading",
                  AnswerProof(node))
