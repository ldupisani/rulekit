"""A strict threshold and its inclusive opposite partition one population."""
from collections import Counter, defaultdict
from math import isfinite, isclose

from . import consumer
from ..answer import Answer
from ..evaluate import evaluate
from ..model import PopulationEvidence, Quantity
from ..numeric_evidence import audit_numeric_mentions
from ..reference_bindings import referenced_forms_agree
from ..reference_identity import flat_reference
from ..source_coverage import uncovered_document_units
from ..temporal import finite_source_agrees


@consumer('threshold-complement', applicable=lambda s: bool(s.by_kind(PopulationEvidence)),
    batch_kinds=(),
    fact_kinds=("PopulationEvidence", "Quantity"),
)
def consume(ctx):
    def decline(reason):
        return Answer('decline', None, reason)

    rows = list(ctx.store.by_kind(PopulationEvidence))
    shares = [r for r in rows if r.kind == 'share']
    totals = [r for r in rows if r.kind == 'population']
    if ctx.query.get("result") == "size":
        from ..composition_evidence import closed_evidence
        from ..evidence_selection import Selection
        if len(totals) != 1 or len(shares) > 1 or len(rows) != len(totals) + len(shares):
            return decline("one indexed collection must be identified")
        total, = totals
        identity = (total.entity, total.member, total.scope)
        operands = [(r, [r.value] + ([r.boundary_value] if r.boundary_value is not None else []))
                    for r in rows]
        if (identity != tuple(ctx.query[k] for k in ("entity", "member", "scope"))
                or not total.scope or not float(total.value).is_integer()
                or not finite_source_agrees(ctx, total, ctx.match.slots["aux"].surface)
                or not referenced_forms_agree((*ctx.premises, ctx.question), flat_reference(total.entity), ctx.reg)
                or any(r.provenance.assumption or (r.entity, r.member, r.scope) != identity for r in rows)
                or not closed_evidence(ctx, rows, operands)):
            return decline("the owner, population and label must agree")
        ctx.log.consumed_component_keys.update(r.key() for r in rows)
        return Selection(total, (total,), tuple(shares)).project(
            ctx, "population-size", total.value, "Population for the named collection", unit=total.member)
    # An unindexed population reuses ordinary ownership evidence. An indexed
    # share must still have an explicitly matching indexed total.
    if len(shares) == 1 and not shares[0].scope and not totals:
        quantities = list(ctx.store.by_kind(Quantity))
        if len(quantities) != 1:
            return decline('one explicit unindexed population count is required')
        quantity = quantities[0]
        if (not ctx.reg.word_in_category(quantity.verb, 'possession_state')
                or quantity.occurrence is not None or quantity.time is not None
                or quantity.owner or quantity.qualifier or quantity.measure_qualifier or quantity.label
                or quantity.entity_ref is None or not quantity.entity_ref.resolved
                or quantity.entity_ref.described):
            return decline('the unindexed population needs an unqualified ownership count')
        totals = [PopulationEvidence(kind='population', position=-1,
                                     entity=quantity.entity, member=quantity.measure,
                                     value=quantity.value, provenance=quantity.provenance)]
    if (len(shares) != 1 or len(totals) != 1
            or any(r.kind not in {'share', 'population'} for r in rows)
            or ctx.store.collisions or ctx.store.quarantined):
        return decline('one threshold share and one scoped population are required')
    share, total = shares[0], totals[0]
    # A common antecedent alone cannot reconcile incompatible possessives
    # across the report, a conditional count and the question.
    if not referenced_forms_agree((*ctx.premises, ctx.question), flat_reference(share.entity), ctx.reg):
        return decline('the population owner has conflicting references')
    numeric = share.boundary_value is not None
    requested_numeric = ctx.query.get('boundary_value')
    if (numeric != (requested_numeric is not None)
            or numeric and (not isfinite(share.boundary_value)
                            or share.boundary_value != float(requested_numeric))
            or not numeric and share.boundary_label != ctx.query.get('boundary_label')):
        return decline('the query must preserve the exact numeric or categorical boundary')
    if (total.scope != share.scope or not share.entity or total.entity != share.entity
            or total.member != share.member or ctx.query['member'] != total.member
            or ('owner' in ctx.match.slots and not ctx.query.get('entity'))
            or (ctx.query.get('entity') and ctx.query['entity'] != total.entity)
            or ctx.query['assessment'] != share.assessment or share.provenance.assumption
            or not all(isfinite(v) for v in (share.value, total.value))
            or not 0 <= share.value <= 1 or total.value < 0
            or not float(total.value).is_integer()):
        return decline('the collection, assessment, member type and population owner must match')

    def lower(op):
        return ctx.reg.word_in_category(op, 'threshold_lower')

    def upper(op):
        return ctx.reg.word_in_category(op, 'threshold_upper')

    same = (lower(share.operator) and lower(ctx.query['operator'])
            or upper(share.operator) and upper(ctx.query['operator']))
    opposite = (lower(share.operator) and upper(ctx.query['operator'])
                or upper(share.operator) and lower(ctx.query['operator']))
    inclusive = ctx.query['inclusive'] == 'true'
    if not (same and not inclusive or opposite and inclusive):
        return decline('only an identical strict threshold or its inclusive opposite is determined')
    expected = defaultdict(Counter)
    expected[share.provenance.sentence][share.value] += 1
    expected[total.provenance.sentence][total.value] += 1
    if numeric:
        expected[share.provenance.sentence][share.boundary_value] += 1
        expected[ctx.question.sentence_index][float(requested_numeric)] += 1
    # A proposition can describe a report. Only the structured reader
    # establishes which observer, population and boundary the share applies to.
    if (uncovered_document_units(ctx.premises, ctx.question, ctx.match.consumed,
                                 require_structured=True)
            or audit_numeric_mentions((*ctx.premises, ctx.question), expected,
                                      missing='missing', duplicate='duplicate')):
        return decline('the threshold partition must account for all source content')
    value = evaluate('n * (1 - f)' if opposite else 'n * f',
                     {'n': total.value, 'f': share.value}, ctx.log,
                     source='threshold-population-partition')
    if not isclose(value, round(value), abs_tol=1e-8):
        return decline('the share does not describe whole population members')
    ctx.log.consumed_component_keys.update(r.key() for r in rows)
    if ctx.query.get("result") == "percent":
        from ..evidence_selection import Selection
        if total.value <= 0:
            return decline("a population percentage needs a nonempty denominator")
        percent = evaluate("100 * count / total", {"count": value, "total": total.value},
                           ctx.log, source="threshold-percentage")
        return Selection(share, (share,), (total,)).project(
            ctx, "threshold-percentage", percent, "Use the inclusive complement on the same population")
    return Answer('number', value, 'Count the stated strict threshold or its exact inclusive complement.')
