"""Apply an explicitly adopted input/output ratio to a scoped output demand."""
from collections import Counter, defaultdict
from math import isfinite

from . import consumer
from ..answer import Answer
from ..evaluate import evaluate
from ..model import SpecificationEvidence
from ..numeric_evidence import audit_numeric_mentions
from ..rate_calculation import apply_ratio, convert_units
from ..source_coverage import uncovered_document_units


@consumer('specification-scale', applicable=lambda s: bool(s.by_kind(SpecificationEvidence)),
    batch_kinds=(),
    fact_kinds=("SpecificationEvidence",),
)
def consume(ctx):
    def decline(reason):
        return Answer('decline', None, reason)

    rows = list(ctx.store.by_kind(SpecificationEvidence))
    if (ctx.store.collisions or ctx.store.quarantined
            or any(r.provenance.assumption for r in rows)):
        return decline('the specification and its application must be asserted and unambiguous')
    by_kind = defaultdict(list)
    for row in rows:
        by_kind[row.kind].append(row)
    if any(len(group) != 1 for group in by_kind.values()):
        return decline('each specification role must have one definition')
    if ctx.query.get("role") == "basis":
        from ..composition_evidence import closed_evidence
        from ..evidence_selection import Selection
        from ..temporal import finite_source_agrees
        from ..learn import _lemma
        if "reference" not in by_kind or set(by_kind) - {"reference", "application"}:
            return decline("a single counted specification is required")
        source, = by_kind["reference"]
        q = ctx.query
        basis = ctx.query_number("count")
        verbs = [_lemma(u) for u in ctx.premises[source.provenance.sentence].units if u.sense() == "verb"]
        if ((source.scope, source.measure, source.output_measure, source.output_value) !=
                (q["scope"], q["input_item"], q["output_item"], basis)
                or source.input_item != source.measure or source.output_item != source.output_measure
                or verbs != [q["verb"]] or not finite_source_agrees(ctx, source, ctx.match.slots["aux"].surface)
                or any(r.scope != source.scope or r.output_item != source.output_item for r in rows)
                or not closed_evidence(ctx, rows, [(r, [r.value, r.output_value] if r is source
                                                     else [r.output_value]) for r in rows], question_values=[basis])):
            return decline("the specification must match the requested input and output basis")
        ctx.log.consumed_component_keys.update(r.key() for r in rows)
        value = evaluate("input", dict(input=source.value), ctx.log, source="specification-basis")
        return Selection(source, (source,)).project(ctx, "specification-basis", value,
                                                   "Input for the specified output count", unit=source.measure)
    expected = defaultdict(Counter)
    if set(by_kind) == {'reference', 'application'}:
        reference, target = by_kind['reference'][0], by_kind['application'][0]
        entity = target.entity
        if (not reference.scope or reference.scope != target.scope
                or reference.output_item != target.output_item
                or reference.provenance.sentence >= target.provenance.sentence):
            return decline('the application must identify the stated specification and output')
        population = 1.0  # Direct output demand, not a source-stated population.
        expected[target.provenance.sentence][target.output_value] += 1
    elif set(by_kind) == {'context', 'reference', 'reuse', 'target'}:
        context, reference, reuse, target = (
            by_kind[k][0] for k in ('context', 'reference', 'reuse', 'target'))
        entity = context.entity
        scope = target.scope_ref
        if (scope is None or not scope.resolved
                or (context.scope and context.scope_ref != scope)):
            return decline('the demand must identify the same scope and owner as the plan')
        if reuse.scope == '$anaphor:population$':
            if not ctx.reg.word_in_category(target.population_item, 'person'):
                return decline('a universal person reference needs an explicitly counted human population')
        elif reuse.scope and scope != reuse.scope_ref:
            return decline('the adopted ratio must apply to the same scope and owner')
        if (entity != reuse.entity or (reference.entity and reference.entity != entity)
                or len({context.output_item, reference.output_item, target.output_item}) != 1
                or not context.provenance.sentence < reference.provenance.sentence
                < reuse.provenance.sentence < target.provenance.sentence
                or not isfinite(target.population) or target.population <= 0
                or not float(target.population).is_integer()):
            return decline('the context, reference, adoption and population must describe one plan')
        population = target.population
        expected[target.provenance.sentence].update((population, target.output_value))
    else:
        return decline('a reference ratio needs an explicit matching application or serving plan')
    if (entity != ctx.query['entity'] or reference.input_item != ctx.query['input_item']
            or not all(isfinite(v) and v > 0 for v in
                       (reference.value, reference.output_value, target.output_value))):
        return decline('the requested input and actor must match a positive input/output specification')
    expected[reference.provenance.sentence].update((reference.value, reference.output_value))
    for row in (reference, target):
        if row.output_count is not None:
            if not isfinite(row.output_count) or row.output_count <= 0 or not float(row.output_count).is_integer():
                return decline('an explicit output count must be a positive integer')
            expected[row.provenance.sentence][row.output_count] += 1
        elif row.output_container and row.output_number != 'singular':
            return decline('a package size alone does not state how many packages')
    if (uncovered_document_units(ctx.premises, ctx.question, ctx.match.consumed)
            or audit_numeric_mentions((*ctx.premises, ctx.question), expected,
                                      missing='missing', duplicate='duplicate',
                                      additional_kinds=('attributive_count',))):
        return decline('every input, output and condition must belong to the specification')

    def output_amount(row):
        if row.output_count is None:
            return row.output_value
        return evaluate('count * size', {'count': row.output_count, 'size': row.output_value},
                        ctx.log, source=f'specification-{row.kind}-packages')

    size = convert_units(output_amount(target), target.output_measure, reference.output_measure,
                         ctx.reg, ctx.log, source='specification-output-unit')
    if size is None:
        return decline('output quantities must use compatible units')
    demand = evaluate('population * size', {'population': population, 'size': size},
                      ctx.log, source='specification-output-demand')
    amount = apply_ratio(reference.value, output_amount(reference), demand, ctx.log,
                         source='specification-input-required')
    value = convert_units(amount, reference.measure, ctx.query['measure'],
                          ctx.reg, ctx.log, source='specification-input-unit')
    if value is None:
        return decline('the requested input unit is not convertible')
    ctx.log.consumed_component_keys.update(r.key() for r in rows)
    return Answer('number', value, 'Apply the stated input/output ratio to the explicitly adopted output demand.')


def planned_output(ctx):
    """Project the goal of an adopted specification without asserting completion."""
    from ..answer import AnswerAssumption
    from ..composition_evidence import closed_evidence
    from ..evidence_selection import Selection
    from ..learn import _lemma
    from ..temporal import PRESENT, factual_perspective, logic_perspective
    from .stated import decline, unscoped

    rows = sorted(ctx.store.by_kind(SpecificationEvidence), key=lambda r: r.provenance.sentence)
    if [r.kind for r in rows] != ["reference", "application"]:
        return None
    source, target = rows
    aux = ctx.match.slots.get("aux")
    if not aux or factual_perspective(aux.surface, ctx.reg) != PRESENT:
        return None
    actions = [u for u in ctx.premises[target.provenance.sentence].units if u.sense() == "verb"]
    if (unscoped(ctx) or target.entity != ctx.query["entity"] or target.scope != source.scope
            or source.output_item != target.output_item or target.output_measure != target.output_item
            or target.output_item != ctx.query["measure"] or ctx.query.get("measure_qualifier")
            or len(actions) != 2 or logic_perspective(actions[0].surface, ctx.reg) != PRESENT
            or _lemma(actions[1]) != ctx.query["verb"] or source.output_measure != target.output_measure
            or not closed_evidence(ctx, rows, [(source, [source.value, source.output_value]),
                                               (target, [target.output_value])])):
        return decline("the target must match the actor and purpose of the adopted plan")
    assumption = AnswerAssumption("planned-output", "Report the intended output of the plan. Completion is unknown.",
                                  (target.provenance.sentence,))
    ctx.log.consumed_component_keys.update(r.key() for r in rows)
    return Selection(target, (target,), (source,)).project(
        ctx, "planned-output", target.output_value, assumption.description,
        unit=target.output_measure, assumptions=(assumption,))
