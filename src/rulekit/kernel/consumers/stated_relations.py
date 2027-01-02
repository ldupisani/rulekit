"""Retrieve independently stated relationships without inventing either operand."""
from ..evidence_contract import Evidence
from . import consumer
from .stated import decline, select, stated, unscoped
from ..model import (
    AllocationRatio, BatchEvidence, FractionQuantity, MixtureEvidence, Quantity,
    Rate, Relation,
)
from ..temporal import supported_by_auxiliary
from ..totals import _sign
from ..source_coverage import uncovered_units


def _simple_relation(ctx, row):
    q = ctx.query
    return (row.measure == q["measure"] and row.verb == q["verb"]
            and not row.provenance.scope and not row.standard_measure
            and not row.measure_qualifier and not row.standard_qualifier
            and not row.subject_offset and not row.standard_offset
            and not row.subject_ref.described and not row.standard_ref.described
            and row.subject_ref.resolved and row.standard_ref.resolved
            and {row.subject, row.standard} == {q["a"], q["b"]})


def _complete_comparison(ctx, row):
    """A shorter reader cannot discard a repeated predicate or its polarity."""
    premise = next((p for p in ctx.premises if p.sentence_index == row.provenance.sentence), None)
    if not premise:
        return False
    # A coordinator between two independently read comparisons belongs to
    # neither fact. Both predicates must still have a complete reading.
    predicates = [u.span[0] for u in premise.units if u.sense() == "verb"
                  and u.features.get("pattern_consumed")]
    return all(u.sense() == "conjunction" and predicates and min(predicates) < u.span[0] < max(predicates)
               for u in uncovered_units(premise))


def direct_difference(ctx):
    """A pure delta can stand on its own. Keep the two-total calculation
    when there are holdings or changes to reconcile.
    """
    goal = ctx.reg.word_in_category(ctx.query.get("verb", ""), "direct_quantity_goal_predicate")
    if not ctx.query.get("direction") or (not goal and ctx.store.by_kind(Quantity)):
        return None
    rows = [r for r in ctx.store.by_kind(Relation)
            if _simple_relation(ctx, r) and r.factor == 1]
    if goal:
        rows = [r for r in rows if supported_by_auxiliary(
            r, ctx.query.get("evidence_temporal_perspective"), ctx.reg)]
    elif not rows:
        return None
    row = select(ctx, rows, "offset")
    sign = _sign(ctx.query["direction"], ctx.reg, strict=True)
    if (not row or not sign or unscoped(ctx) or ctx.query.get("qualifier")
            or not _complete_comparison(ctx, row)):
        return decline("an explicit difference needs one directed, unqualified relation")
    offset = row.offset if row.subject == ctx.query["a"] else -row.offset
    if offset * sign < 0:
        return decline("the requested direction contradicts the stated offset")
    return stated(ctx, row, abs(offset), "offset", unit=row.measure)


@consumer("stated-factor", time_scoped=True, batch_kinds=(), fact_kinds=("Relation",))
def factor(ctx):
    extent = ctx.match.slots.get("extent") if ctx.match else None
    if extent and (extent.features.get("qualifier") or not ctx.query_reference("b")
                   or not ctx.query_reference("b").resolved):
        return decline("the comparison standard and dimension must be unambiguous")
    row = select(ctx, (r for r in ctx.store.by_kind(Relation)
                       if _simple_relation(ctx, r) and not r.offset
                       and r.subject == ctx.query["a"]), "factor")
    if unscoped(ctx) or not row or row.factor <= 0 or not _complete_comparison(ctx, row):
        return decline("a factor needs the same action, standard and item")
    return stated(ctx, row, row.factor, "factor")


@consumer("stated-ratio", time_scoped=True, batch_kinds=(), fact_kinds=("AllocationRatio",))
def ratio(ctx):
    q = ctx.query
    if q.get("result") == "fraction":
        from ..evidence_selection import Selection
        from ..evaluate import evaluate
        rows = list(ctx.store.by_kind(AllocationRatio))
        if unscoped(ctx) or len(rows) != 1 or len(ctx.store.facts) != 1:
            return decline("a member share needs one ownership ratio")
        row, = rows
        if (not row.holding or row.source or row.group_size != 2 or row.first == row.second
                or q["entity"] not in (row.first, row.second) or q["item"] != row.resource
                or ctx.match.slots["items"].features.get("qualifier")
                or min(row.numerator, row.denominator) <= 0):
            return decline("the named holder must belong to the complete ratio")
        part = row.numerator if q["entity"] == row.first else row.denominator
        value = evaluate("part / (a + b)", dict(part=part, a=row.numerator, b=row.denominator),
                         ctx.log, source="ratio-fraction")
        ctx.log.consumed_allocation_ratio_keys.add(row.key())
        return Selection(row, (row,)).project(ctx, "ratio-fraction", value, "Member part over all parts")
    row = select(ctx, (r for r in ctx.store.by_kind(AllocationRatio)
                       if r.resource == q["item"] and r.group_size == 2
                       and not r.source and {r.first, r.second} == {q["first"], q["second"]}),
                 "ordered-ratio")
    if (unscoped(ctx) or not row or q["first"] == q["second"]
            or any(ctx.match.slots[k].features.get("qualifier") for k in ("left", "right"))):
        return decline("one ordered allocation of the requested resource is required")
    a, b = row.numerator, row.denominator
    if q["first"] == row.second:
        a, b = b, a
    return stated(ctx, row, f"{a:g}:{b:g}", "ordered-ratio")


def _share_action(row):
    if isinstance(row, FractionQuantity) or row.kind == "acquired-discard":
        return row.verb
    if row.kind == "group-rejected" and row.provenance.attribution:
        return row.provenance.attribution.predicate
    return None


@consumer("stated-share", time_scoped=True, batch_kinds=(), fact_kinds=(), branch="role",
          cases=(("visibility", Evidence(("visibility-partition",), ())),
                 ("event", Evidence(("acquired-discard", "group-rejected"), ("FractionQuantity",)))))
def share(ctx):
    q = ctx.query
    if unscoped(ctx):
        return decline("the requested share is not fully scoped")
    rows = list(ctx.store.by_kind(BatchEvidence))
    if q["role"] == "visibility":
        candidates = [r for r in rows if r.kind == "visibility-partition"
                      and r.measure == q["item"] and r.attribute == q["attribute"]]
    else:
        candidates = [r for r in [*ctx.store.by_kind(FractionQuantity), *rows]
                      if (r.entity, r.measure, _share_action(r)) == (q["entity"], q["item"], q["verb"])]
    row = select(ctx, candidates, "stated-share")
    if not row:
        return decline("the requested share must be stated for this population and predicate")
    if isinstance(row, FractionQuantity):
        if row.pool_qualifier:
            return decline("the requested population must identify the qualified pool")
        ctx.log.consumed_fraction_keys.add(row.key())
    else:
        ctx.log.consumed_batch_keys.add(row.key())
    fraction = row.value if q["role"] == "visibility" else row.fraction
    percent = "scale" not in q or ctx.reg.word_in_category(q["scale"], "percent_word")
    return stated(ctx, row, fraction, "share", factor=100 if percent else 1)


def _comparison_sources(ctx, *, derived=False):
    """Require a unique complete comparison and the standard's own rate."""
    from ..learn import simple_rate_evidence_units
    from ..rate_query import collective_rate_subject, rate_subject_reference

    relations = ctx.store.by_kind(Relation)
    rates = ctx.store.by_kind(Rate)
    if (len(relations) != 1 or len(rates) != 1
            or len(ctx.store.facts) != (3 if derived else 2)
            or ctx.store.collisions or ctx.store.quarantined
            or uncovered_units(ctx.question, ctx.match.consumed)):
        return None
    relation, anchor = relations[0], rates[0]
    if (not relation.standard_span or relation.standard_span[0] != anchor.per
            or relation.standard_span[1] <= 0 or relation.provenance.scope
            or relation.provenance.assumption or relation.provenance.modal
            or relation.subject_ref.described or not relation.subject_ref.resolved
            or relation.subject_ref != ctx.query_reference()
            or relation.verb != ctx.query.get("verb") or relation.verb != anchor.verb
            or anchor.provenance.modal or anchor.provenance.distributive
            or relation.standard_ref != rate_subject_reference(anchor, ctx.premises, ctx.reg)):
        return None
    source = relation.provenance.comparison_event
    asked = ctx.query_unit("entity")
    if (not source or not asked or source.subject_number != asked.features.get("number")
            or collective_rate_subject(ctx, anchor) != (source.standard_number == "plural")
            or any(ctx.reg.unit_in_category(u, "future_modal") for u in ctx.question.units)):
        return None
    # The question selects the first predicate. The rate must independently
    # match the repeated predicate, which can have a different tense.
    if relation.offset_unit:
        support = "past_factual_auxiliary" if source.subject_past else "present_do_support"
        if not any(ctx.reg.unit_in_category(u, support) for u in ctx.question.units):
            return None
    event = anchor.provenance.attribution
    if event and (event.actor_indefinite or event.recipient or event.site or event.period
                  or event.actor and event.actor != relation.standard_ref):
        return None
    for reading in ctx.premises:
        covered = ()
        if reading.sentence_index == anchor.provenance.sentence:
            covered = simple_rate_evidence_units(reading, anchor, ctx.reg)
            if relation.offset_unit:
                tenses = {ctx.reg.unit_in_category(u, "past_tense_clause_verb")
                          for u in reading.units if u.uid in covered and u.sense() == "verb"}
                if tenses != {source.standard_past}:
                    return None
        if uncovered_units(reading, covered):
            return None
    return relation, anchor


def compared_money(ctx):
    """Use a rate only inside the standard's interval, in the offset's unit."""
    from ..answer import Answer, AnswerProof, ProofStep, SemanticNode
    from ..evaluate import evaluate
    from ..monetary import convert_money
    from ..rate_calculation import apply_rate
    from ..rate_query import unsupported_rate_scope

    pair = _comparison_sources(ctx)
    if not pair or unsupported_rate_scope(ctx.query):
        return decline("the comparison needs one rate for the same participant, action and period")
    relation, anchor = pair
    unit = relation.offset_unit
    if (not ctx.reg.word_in_category(relation.measure, "mass_currency_noun")
            or relation.measure_qualifier or relation.standard_qualifier
            or anchor.content_ref or anchor.value < 0):
        return decline("the rate must measure the same monetary amount")
    measure = ctx.query["measure"]
    if measure in ("currency", relation.measure):
        requested = ctx.query.get("req_unit") or unit
    elif ctx.reg.word_in_category(measure, "currency_unit") and not ctx.query.get("req_unit"):
        requested = measure
    else:
        return decline("the question must ask for the compared amount or a denomination")
    duration = relation.standard_span[1]
    subtotal = apply_rate(anchor, duration, ctx.log, source="comparison/standard-span")
    standard = convert_money(subtotal, anchor.measure, unit, ctx.reg, ctx.log)
    if standard is None:
        return decline("the rate and offset need compatible denominations")
    total = evaluate("factor * standard + offset", dict(
        factor=relation.factor, standard=standard, offset=relation.offset,
    ), ctx.log, source="comparison/offset")
    value = convert_money(total, unit, requested, ctx.reg, ctx.log)
    if value is None or value < 0:
        return decline("no nonnegative amount is supported in the requested denomination")
    detail = "Apply the standard's rate over its stated duration before scaling and adding the signed offset."
    result = SemanticNode("amount", (("value", value), ("unit", requested)))
    proof = AnswerProof(result, (
        ProofStep("inference/comparison-amount", result, (relation, anchor), detail),
    ))
    return Answer("number", value, detail, proof)


def _compared_rate(ctx):
    """Project one parallel event on the comparison's explicit one-period basis."""
    from ..answer import Answer, AnswerProof, ProofStep, SemanticNode

    pair = _comparison_sources(ctx, derived=True)
    amounts = ctx.store.by_kind(Quantity)
    if not pair or len(amounts) != 1:
        return None
    relation, anchor = pair
    amount, = amounts
    if (relation.standard_span != (ctx.query["per"], 1)
            or relation.measure != ctx.query["measure"] or relation.measure != anchor.measure
            or amount.provenance.source != "synth/relation"
            or amount.provenance.sentence != relation.provenance.sentence
            or amount.entity_ref != relation.subject_ref or amount.verb != relation.verb
            or amount.measure != relation.measure):
        return None
    detail = "The comparison and the anchor rate use the same single period."
    result = SemanticNode("rate", (("value", amount.value), ("per", anchor.per)))
    proof = AnswerProof(result, (
        ProofStep("inference/comparison-rate", result, (relation, anchor), detail),
    ))
    return Answer("number", amount.value, detail, proof)


@consumer("stated-rate", time_scoped=True, applicable=lambda s: bool(s.by_kind(Rate)) or any(
    r.kind == "activity-duration" for r in s.by_kind(BatchEvidence)),
    batch_kinds=("activity-duration",),
    fact_kinds=("Quantity", "Rate", "Relation"),
    applicable_kinds=("activity-duration",),
)
def rate(ctx):
    from .activity_evidence import interval_answer
    average = interval_answer(ctx, average=True)
    if average is not None:
        return average
    if ctx.match and ctx.match.slots.get("average"):
        return decline("an average needs an observed output and duration")
    q = ctx.query
    if q.get("activity"):
        rows = [r for r in ctx.store.by_kind(BatchEvidence)
                if r.kind == "activity-duration" and r.marker == q["per"]
                and r.container == q["activity"]]
    else:
        rows = [r for r in ctx.store.by_kind(Rate)
                if r.per == q["per"] and r.denominator is None]
    row = select(ctx, (r for r in rows if (r.entity, r.verb, r.measure)
                        == (q["entity"], q["verb"], q["measure"])), "stated-rate")
    if not row and not q.get("activity"):
        projected = _compared_rate(ctx)
        if projected is not None:
            return projected
    if unscoped(ctx) or not row:
        return decline("the rate must be stated on the requested basis")
    if isinstance(row, BatchEvidence):
        ctx.log.consumed_batch_keys.add(row.key())
    return stated(ctx, row, row.value, "rate", unit=row.measure)


def direct_composition(ctx):
    rows = list(ctx.store.by_kind(MixtureEvidence))
    if ctx.query.get("result") != "percentage" or not rows or any(r.kind != "share" for r in rows):
        return None
    q = ctx.query
    row = select(ctx, (r for r in rows if r.source == q["source"] and r.component == q["component"]
                       and (not q.get("entity") or r.entity == q["entity"])
                       and (not q.get("quantity_basis") or r.basis == q["quantity_basis"])),
                 "composition")
    if not row or unscoped(ctx):
        return decline("no unique composition with the requested substance and basis")
    ctx.log.consumed_mixture_keys.add(row.key())
    return stated(ctx, row, row.value, "composition", factor=100, unit=row.basis)


@consumer("stated-discount", time_scoped=True, batch_kinds=(), fact_kinds=("Discount",))
def discount(ctx):
    from ..model import Discount

    row = select(ctx, (r for r in ctx.store.by_kind(Discount)
                       if r.percent and (event := r.provenance.attribution)
                       and event.actor == ctx.query_reference()
                       and event.predicate == ctx.query["verb"]), "discount")
    if unscoped(ctx) or not row:
        return decline("the discount needs an explicitly named recipient")
    return stated(ctx, row, row.value, "discount", factor=100)


@consumer("stated-extent-fraction", time_scoped=True,
    batch_kinds=("ordinal-material-relation",),
    fact_kinds=(),
)
def relative_extent(ctx):
    entity, standard = ctx.query_reference(), ctx.query_reference("standard")
    rows = [r for r in ctx.store.by_kind(BatchEvidence) if r.kind == "ordinal-material-relation"]
    row = select(ctx, (r for r in rows if r.entity_ref == entity and r.container_ref == standard
                       and ctx.reg.word_in_category(r.attribute, "relative_extent_noun")), "extent")
    if unscoped(ctx) or entity == standard or not row or not 0 < row.value <= 1:
        return decline("the fraction needs the stated subject and standard in order")
    ctx.log.consumed_batch_keys.add(row.key())
    return stated(ctx, row, row.value, "extent-fraction")


@consumer("stated-policy", time_scoped=True, batch_kinds=("marginal-discount-policy",), fact_kinds=())
def policy(ctx):
    row = select(ctx, (r for r in ctx.store.by_kind(BatchEvidence)
                       if r.kind == "marginal-discount-policy"
                       and r.measure == r.attribute == ctx.query["item"]), "discount-policy")
    if unscoped(ctx) or not row:
        return decline("one explicit policy must identify both the threshold and the discount")
    # A conditional discount is a rule, never an unconditional price reduction.
    return stated(ctx, row, f"{100 * row.fraction:g}% (>{row.subtotal:g})", "discount-policy",
                  unit=row.measure)
