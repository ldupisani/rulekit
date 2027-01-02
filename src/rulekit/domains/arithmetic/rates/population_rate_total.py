"""Weight per-member average rates by disjoint population shares."""
from collections import Counter, defaultdict
from dataclasses import replace
from math import isfinite

from ....kernel.answer import Answer
from ....kernel.consumers import consumer
from ....kernel.evaluate import evaluate
from ....kernel.model import BatchEvidence
from ....kernel.numeric_evidence import audit_numeric_mentions
from ....kernel.predicate_compatibility import predicates_compatible
from ....kernel.rate_calculation import convert_duration, convert_units
from ....kernel.reference_bindings import anaphoric_forms_agree
from ....kernel.reference_identity import constrains, reference_from_unit
from ....kernel.source_coverage import uncovered_document_units
from ....numeric import magnitude, whole_product


@consumer('population-rate-total', applicable=lambda s: any(
    r.kind == 'population-rate-share' for r in s.by_kind(BatchEvidence)),
    batch_kinds=(
        "population-rate-count", "population-rate-rest", "population-rate-share",
        "population-rate-whole",
    ),
    fact_kinds=(),
    supporting_kinds=("population-rate-attribution", "population-rate-inquiry"),
    applicable_kinds=("population-rate-share",),
)
def consume(ctx):
    def decline(reason):
        return Answer('decline', None, reason)
    rows = list(ctx.store.by_kind(BatchEvidence))
    contexts = [r for r in rows if r.kind == 'population-rate-inquiry']
    sources = [r for r in rows if r.kind == 'population-rate-attribution']
    counts = [r for r in rows if r.kind in {'population-rate-count', 'population-rate-whole'}]
    shares = [r for r in rows if r.kind == 'population-rate-share']
    rests = [r for r in rows if r.kind == 'population-rate-rest']
    if (len(contexts) > 1 or len(sources) > 1 or len(counts) != 1 or len(shares) != 1 or len(rests) != 1
            or len(rows) != len(ctx.store.facts)
            or len(rows) != len(contexts) + len(sources) + len(counts) + len(shares) + len(rests)
            or ctx.store.collisions or ctx.store.quarantined):
        return decline('one observed population and exhaustive subgroup average rates are required')
    count = counts[0]
    inline_whole = count.kind == 'population-rate-whole'
    population_ref = contexts[0].container_ref if contexts else count.container_ref
    observer_ref = contexts[0].entity_ref if contexts else count.entity_ref
    population_unit = ctx.match.slots['population']
    query_population = reference_from_unit(population_unit)
    repeated_count = None
    if population_unit.features.get('value_kind') == 'count':
        try:
            repeated_count = float(ctx.query['population'])
        except (KeyError, TypeError, ValueError):
            return decline('the observer, population count and requested population must agree')
    forms = [r.acquisition for r in (*sources, count)
             if getattr(ctx.reg.lexicon.get(r.acquisition.casefold()), 'anaphoric_form', None)]
    if (population_ref is None or count.container_ref is None or not constrains(count.container_ref, population_ref)
            or not constrains(query_population, population_ref)
            or not inline_whole and (observer_ref is None or count.entity_ref is None
                                     or not constrains(count.entity_ref, observer_ref))
            or forms and not anaphoric_forms_agree(forms, 'singular', ctx.reg)
            or not isfinite(count.value) or count.value <= 0 or not float(count.value).is_integer()
            or count.measure != ctx.query['member']
            or repeated_count is not None and count.value != repeated_count
            or count.provenance.assumption and not ctx.owns_local(count.provenance)
            or any(observer_ref is None or s.entity_ref is None
                   or not constrains(s.entity_ref, observer_ref) for s in sources)
            or any(r.provenance.assumption for r in rows
                   if r is not count and not (inline_whole and r in (*shares, *rests)))):
        return decline('the observer, population count and requested population must agree')
    if inline_whole and (
        count.container_ref != shares[0].entity_ref
        or shares[0].provenance.sentence != count.provenance.sentence
        or not shares[0].source_position < count.source_position < rests[0].source_position
        or any(r.provenance.assumption != count.provenance.assumption for r in (*shares, *rests))
    ):
        return decline('the counted whole and complementary rates must form one complete population partition')
    expected = defaultdict(Counter)
    expected[count.provenance.sentence][count.value] += 1
    if repeated_count is not None:
        expected[ctx.question.sentence_index][repeated_count] += 1
    unit = shares[0].measure
    total_share = 0
    weighted = []
    for row in (*shares, *rests):
        if (not isfinite(row.value) or row.value < 0 or row.measure != unit
                or row in shares and (row.entity_ref is None or not constrains(row.entity_ref, population_ref)
                                     or not isfinite(row.fraction) or not 0 < magnitude(row.fraction) < 1)
                or contexts and row.container and row.container != contexts[0].measure):
            return decline('subgroup rates must describe the same population and measured attribute')
        if row in shares:
            total_share = evaluate('assigned + share', {'assigned': total_share, 'share': row.fraction},
                                   ctx.log, source='assigned-population-share')
            expected[row.provenance.sentence][row.fraction] += 1
            share = row.fraction
        else:
            rest_population = row.entity_ref
            if rest_population is not None:
                qualifiers = tuple(q for q in rest_population.qualifiers
                                   if not ctx.reg.word_in_category(q, 'remaining_partition_attribute'))
                rest_population = replace(rest_population, qualifiers=qualifiers)
            # A coordinated remnant refers to the other clause of this
            # sentence. Only a standalone remnant can refer across sentences.
            if (row.source_position <= shares[-1].source_position
                    or row.placement and row.provenance.sentence != shares[-1].provenance.sentence
                    or rest_population is not None and not constrains(rest_population, population_ref)
                    or row.container and shares[-1].container and row.container != shares[-1].container):
                return decline('the complementary group must follow its explicit same-population share')
            share = evaluate('1 - assigned', {'assigned': total_share}, ctx.log, source='unassigned-population-share')
        expected[row.provenance.sentence][row.value] += 1
        if magnitude(total_share) >= 1 or magnitude(share) <= 0:
            return decline('both reported subgroups must have members')
        members = evaluate('population * share', {'population': count.value, 'share': share},
                           ctx.log, source='subgroup-member-count')
        if not whole_product(count.value, share):
            return decline('the subgroup shares must describe whole population members')
        periods = convert_duration(1, ctx.query['period'], row.marker, ctx.reg, ctx.log,
                                   source='population-rate-period')
        if periods is None:
            return decline('the observation and requested elapsed periods must be compatible')
        if contexts and contexts[0].marker:
            if not predicates_compatible(contexts[0].marker, row.marker, row.marker, ctx.reg):
                return decline('the stated observation frequency must agree with the reported rates')
        weighted.append(evaluate('members * rate * periods',
                                 {'members': members, 'rate': row.value, 'periods': periods},
                                 ctx.log, source='subgroup-period-total'))
    if (uncovered_document_units(ctx.premises, ctx.question, ctx.match.consumed)
            or audit_numeric_mentions((*ctx.premises, ctx.question), expected, missing='missing', duplicate='duplicate')):
        return decline('every reported rate, population and observation condition must be read')
    amounts = {f"group_{i}": value for i, value in enumerate(weighted)}
    value = evaluate(' + '.join(amounts), amounts, ctx.log, source='population-period-total')
    if ctx.reg.word_in_category(ctx.query['measure'], 'currency_measure'):
        value = convert_units(value, unit, ctx.query['measure'], ctx.reg, ctx.log, source='population-total-unit')
        if value is None:
            return decline('the requested monetary unit is incompatible with the observed rates')
    ctx.log.consumed_batch_keys.update(r.key() for r in rows)
    return Answer('number', value, 'sum each disjoint subgroup population multiplied by its per-member average rate')
