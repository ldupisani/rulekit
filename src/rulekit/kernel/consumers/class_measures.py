"""Read a present holding, then project through explicit per-item properties.

Each projection consumes the selected occurrences and cites the premises
that licensed them. A class law alone never introduces a holder.
"""
from __future__ import annotations

from dataclasses import replace
from math import isfinite
from operator import eq, ge, gt, le, lt

from . import consumer
from ..answer import Answer, AnswerProof, ProofStep, SemanticNode
from ..composition_evidence import finish_batch_answer
from ..dimensions import bind_count_to_dimension, canonical_units
from ..evaluate import evaluate, EvaluationError
from ..evidence_contract import Evidence, evidence_selector
from ..evidence_selection import Selection
from ..membership import CLASS_OPENINGS, class_claims, current_memberships, current_source, role_evidence
from ..model import BatchEvidence, Quantified, QuantifiedQuantity, Quantity, VerbalRelation
from ..properties import Measurement, evaluate_property, PropertyError
from ..temporal import PAST, PRESENT, logic_perspective
from ..totals import _entity_total

UNIFORM_DESCRIPTIONS = {"formula-content", "uniform-content", "uniform-mass"}


class Incomplete(ValueError):
    """A missing, ambiguous or incompatible operand."""


def require(condition, reason):
    if not condition:
        raise Incomplete(reason)


def unique(rows, role):
    rows = list(rows)
    require(len(rows) == 1, f"expected one {role}, found {len(rows)}")
    return rows[0]


def step(kind, evidence, **fields):
    return ProofStep(kind, SemanticNode(kind, tuple(fields.items())), tuple(evidence))


@evidence_selector(Evidence(
    (),
    ("Quantified", "VerbalRelation"),
    selectors=(current_memberships, role_evidence),
))
def membership(store, reg, entity, cls, visited=()):
    """Trace an admitted present class assertion back to its actual sources."""
    require(cls not in visited, "circular membership")
    fact = current_memberships(store, reg).get((entity, cls))
    require(fact is not None, "no current membership")
    if fact.provenance.sentence >= 0:
        return role_evidence(store, reg, fact, entity, cls)
    if fact.provenance.source == "synth/subject-role-derivation":
        source = unique((v for v in store.by_kind(VerbalRelation)
                         if v.entity == entity and v.polarity and v.prep and not v.provenance.modal
                         and v.provenance.temporal_perspective == fact.provenance.temporal_perspective
                         and (role := reg.subject_role_derivations.get((v.verb, v.prep)))
                         and f"{role} {v.prep} {v.obj}" == cls), "role attribution")
        return [source, fact]
    paths = []
    for law in store.by_kind(Quantified):
        if (law.pred != cls or not law.polarity or not current_source(law, reg)):
            continue
        try:
            prior = membership(store, reg, entity, law.cls, (*visited, cls))
        except Incomplete:
            continue
        paths.append([*prior, law, fact])
    return unique(paths, "supported membership path")


@evidence_selector(Evidence(
    (),
    ("QuantifiedQuantity", "Quantity"),
    selectors=(membership,),
))
def holding_evidence(store, reg, entity, item):
    rows = [q for q in store.by_kind(Quantity) if q.entity == entity and q.measure == item]
    evidence = []
    for q in rows:
        if q.provenance.source in CLASS_OPENINGS:
            paths = []
            for base in store.by_kind(QuantifiedQuantity):
                if not current_source(base, reg) or (base.measure, base.verb, base.value) != (item, q.verb, q.value):
                    continue
                try:
                    path = membership(store, reg, entity, base.cls)
                except Incomplete:
                    continue
                paths.append([*path, base])
            evidence.extend(unique(paths, "applicable quantity law"))
        else:
            require(q.provenance.sentence >= 0, "unsupported derived opening")
        evidence.append(q)
    return evidence


def plain_holding(ctx, q):
    """Require a complete unmodified participant, finite verb and object."""
    reading = unique((r for r in ctx.premises if r.sentence_index == q.provenance.sentence),
                     "asserted holding")
    units = [u for u in reading.units if u.sense() not in ("article", "punct")]
    require(len(units) == 3 and units[1].sense() == "verb"
            and units[2].features.get("value") == q.value
            and not (q.entity_ref.described or q.provenance.modal or q.provenance.scope),
            "the holding is restricted")
    if ctx.reg.word_in_category(q.verb, "state"):
        require(logic_perspective(units[1].surface, ctx.reg, singular=True) == PRESENT,
                "the holding is not current")
    return units[2]


@evidence_selector(Evidence(
    (),
    ("Quantity",),
    selectors=(_entity_total, holding_evidence),
))
def current(ctx, entity, item, *, allow_default=False):
    rows = [f for f in ctx.store.by_kind(Quantity) if (f.entity, f.measure) == (entity, item)]
    require(rows and entity and all(
        not (q.time or q.measure_qualifier or q.entity_ref.described or q.label
             or q.provenance.modal or q.provenance.temporal or q.provenance.scope)
        and q.entity_ref.resolved and q.entity_ref.head == entity
        and (q.provenance.temporal_perspective is None
             or logic_perspective(q.provenance.temporal_perspective, ctx.reg) == PRESENT)
        for q in rows), "no unqualified current quantity for this participant")
    states = [q for q in rows if ctx.reg.word_in_category(q.verb, "state")]
    require(len(states) == 1 or (allow_default and not states), "missing or competing opening amounts")
    for q in rows:
        if q.provenance.sentence >= 0:
            item_unit = plain_holding(ctx, q)
            require(not item_unit.features.get("attributes"), "the item has an additional restriction")
    sources = holding_evidence(ctx.store, ctx.reg, entity, item)
    value = _entity_total(ctx.store, ctx.reg, entity, item, ctx.log)
    require(value is not None and isfinite(value) and value >= 0 and float(value).is_integer(),
            "a discrete holding needs an exact nonnegative count")
    return value, step("current-holding", sources, entity=entity, unit=item, value=value)


def complete(ctx, steps):
    """Do not close a calculation using a partial inventory of the story."""
    sources = {id(f) for s in steps for f in s.evidence}
    require(all(id(f) in sources for f in ctx.store.facts),
            "additional facts lie outside the selected account")
    require({f.provenance.sentence for s in steps for f in s.evidence} >=
            {r.sentence_index for r in ctx.premises}, "an assertion has no supported interpretation")
    require(not any(u.uid not in ctx.match.consumed and u.sense() not in ("article", "punct")
                    for u in ctx.question.units), "unread question restriction")


@consumer("holding-verdict",
    batch_kinds=(),
    fact_kinds=(),
    selectors=(current, class_claims),
)
def holding_verdict(ctx):
    q = ctx.query
    entity, item = q["entity"], q["measure"]
    try:
        value, opening = current(ctx, entity, item, allow_default=True)
        steps = [opening]
        # A historical assertion about this same class cannot change a
        # current count. Cite the exclusion separately from the witnesses.
        claims = list(class_claims(ctx.store))
        selected = {key for key, f in claims if f in opening.evidence}
        past = [f for key, f in claims if key in selected and not (
            f.provenance.modal or f.provenance.assumption
        ) and logic_perspective(f.provenance.temporal_perspective, ctx.reg) == PAST]
        if past:
            steps.append(step("exclude-historical-membership", past, entity=entity))
        complete(ctx, steps)
        target = ctx.query_number("threshold")
        require(isfinite(target) and target >= 0 and float(target).is_integer(),
                "the threshold must be a whole count")
        comparison = q["comparison"]
        if comparison == "strict":
            comparison = "above" if ctx.reg.word_in_category(q["direction"], "more_dir") else "below"
        test = {"equal": eq, "minimum": ge, "maximum": le, "above": gt, "below": lt}[comparison]
        verdict = "yes" if test(value, target) else "no"
        node = SemanticNode("holding-verdict", (("entity", entity), ("unit", item),
                            ("value", value), ("comparison", comparison), ("threshold", target)))
        return Answer("verdict", verdict, f"holding of {entity} ({item}) = {value:g}",
                      AnswerProof(node, (*steps, ProofStep("comparison", node))))
    except Incomplete as exc:
        return Answer("verdict", "undetermined", str(exc))


@consumer("holding-statistic",
    batch_kinds=(),
    fact_kinds=(),
    selectors=(current,),
)
def holding_statistic(ctx):
    from .list_statistic import statistic
    holders = ctx.query["holders"]
    try:
        require(len(set(holders)) == len(holders) >= 2, "the roster must be distinct")
        item = ctx.query["measure"]
        values, steps = zip(*(current(ctx, name, item) for name in holders))
        complete(ctx, steps)
        answer = statistic(ctx, ctx.query["stat"], values)
        if answer.committed:
            summary = step("statistic", (), statistic=ctx.query["stat"], unit=item, value=answer.value)
            answer.proof = AnswerProof(summary.conclusion, (*steps, summary))
        return answer
    except Incomplete as exc:
        return Answer("decline", None, str(exc))


@consumer("class-quantity", require_clean_store=True, require_no_assumptions=True,
          applicable=lambda s: bool(s.by_kind(QuantifiedQuantity)),
    batch_kinds=("formula-content", "uniform-content", "uniform-mass"),
    fact_kinds=("ClassRefinement", "QuantifiedAdjustment", "QuantifiedQuantity", "Quantity"),
    selectors=(current,),
)
def class_quantity(ctx):
    from .stated import stated, decline
    rows = list(ctx.store.by_kind(QuantifiedQuantity))
    if len(rows) != 1:
        return decline("one unqualified quantity law is required")
    row, = rows
    if "base" in ctx.query:
        from ..model import QuantifiedAdjustment, ClassRefinement
        from ..patterns import _polarity_of
        from .stated import select, unscoped
        q = ctx.query
        link = select(ctx, (r for r in ctx.store.by_kind(ClassRefinement)
                            if (r.subclass, r.superclass) == (q["cls"], q["base"])), "refinement")
        adjustment = select(ctx, ctx.store.by_kind(QuantifiedAdjustment), "class-adjustment")
        if (not link or not adjustment or unscoped(ctx)
                or (row.cls, row.measure, row.verb) != (q["base"], q["measure"], q["verb"])
                or (adjustment.cls, adjustment.measure, adjustment.verb) != (q["cls"], row.measure, row.verb)
                or adjustment.offset * _polarity_of(ctx.match.slots["delta"], ctx.reg) <= 0
                or row.value + adjustment.offset < 0
                or not all(current_source(r, ctx.reg) for r in (row, adjustment, link))):
            return decline("the adjustment must refine the requested baseline in the requested direction")
        return stated(ctx, adjustment, abs(adjustment.offset), "class-difference",
                      unit=row.measure, supporting=(row, link))
    if ((row.cls, row.measure, row.verb) != tuple(ctx.query[k] for k in ("cls", "measure", "verb"))
            or not current_source(row, ctx.reg)):
        return decline("the class, item and current predicate must agree")
    try:
        # A named member can instantiate the law. Its own inventory must
        # never substitute for, or modify, the universal quantity.
        steps = [step("class-quantity", [row])]
        for entity in dict.fromkeys(q.entity for q in ctx.store.by_kind(Quantity)):
            value, opening = current(ctx, entity, row.measure)
            require(row in opening.evidence and value == row.value, "unrelated or adjusted holding")
            steps.append(opening)
        contents = list(ctx.store.by_kind(BatchEvidence))
        if contents:
            content = unique(contents, "uniform description")
            require(content.entity == row.measure and content.kind in UNIFORM_DESCRIPTIONS
                    and current_source(content, ctx.reg), "unrelated description")
            steps.append(step("object-description", [content]))
        complete(ctx, steps)
    except Incomplete as exc:
        return decline(str(exc))
    ctx.log.consumed_batch_keys.update(c.key() for c in contents)
    return stated(ctx, row, row.value, "class-quantity", unit=row.measure, supporting=tuple(contents))


def specimen(ctx, content, steps):
    """Count one explicitly uniform specimen or all specimens of an established holder."""
    q = ctx.query
    each = q["operation"] == "specimen"
    require(content.measure == q["unit"] and content.attribute == q["formula"]
            and (not each or content.entity == q["item"]), "different specimen, unit or substance")
    if each:
        if ctx.store.by_kind(Quantity):
            owner = unique((r.entity for r in ctx.store.by_kind(Quantity)
                            if r.measure == content.entity), "specimen owner")
            _, opening = current(ctx, owner, content.entity)
            steps.append(opening)
        elif ctx.store.by_kind(QuantifiedQuantity):
            law = unique(ctx.store.by_kind(QuantifiedQuantity), "class quantity")
            require(law.measure == content.entity and current_source(law, ctx.reg)
                    and not law.provenance.assumption, "unrelated class quantity")
            steps.append(step("class-quantity", [law]))
        value = content.value
    else:
        count, opening = current(ctx, q["entity"], content.entity)
        steps.append(opening)
        value = multiply(ctx, count, content.value)
    steps.append(step("specimen-content", [content], value=value, unit=content.measure))
    return value, content.measure


def inherited_count(ctx):
    """A uniform description is compatible with the count of its objects."""
    from ..temporal import factual_perspective
    q = ctx.query
    aux = ctx.match.slots.get("aux") if ctx.match else None
    contents = [r for r in ctx.store.by_kind(BatchEvidence) if r.entity == q["measure"]
                and r.kind in UNIFORM_DESCRIPTIONS]
    if not (contents and ctx.store.by_kind(QuantifiedQuantity) and aux
            and ctx.reg.word_in_category(q.get("verb", ""), "plain_have_state")):
        return None
    try:
        require(not q.get("measure_qualifier") and factual_perspective(aux.surface, ctx.reg) == PRESENT
                and not any(r.provenance.assumption for r in ctx.store.facts), "restricted holding")
        content = unique(contents, "uniform description")
        count, opening = current(ctx, q["entity"], q["measure"])
        complete(ctx, [opening, step("object-description", [content])])
        return Selection(count, opening.evidence, (content,)).project(
            ctx, "inherited-count", count, "Apply the class quantity to the established member",
            unit=q["measure"], steps=(opening,))
    except Incomplete as exc:
        return Answer("decline", None, str(exc))


def allocation(ctx, policy, entity, steps):
    from .reference_lookup import reference_lookup
    evidence = membership(ctx.store, ctx.reg, entity, policy.entity)
    require(all(v is not None and v > 0 and float(v).is_integer()
                for v in (policy.year, policy.per_member, policy.value)), "invalid allocation basis")
    if ctx.query.get("operation") == "allocation-basis":
        require(ctx.query_number("basis") == policy.per_member, "the allocation basis differs")
        steps.append(step("allocation-basis", [*evidence, policy], year=policy.year,
                          basis=policy.per_member, value=policy.value))
        return policy.value
    year = int(policy.year)
    result = reference_lookup(replace(ctx, query=dict(entity=entity, attribute=policy.attribute, year=year)))
    require(result.committed, result.reason)
    require(result.value % policy.per_member == 0, "allocation would require a rounding policy")
    count = evaluate("population / basis * rate", dict(
        population=result.value, basis=policy.per_member, rate=policy.value,
    ), ctx.log, source="reference-allocation")
    steps.append(step("reference-allocation", [*evidence, policy], entity=entity, year=year,
                      attribute=policy.attribute, population=result.value, value=count, unit=policy.measure))
    return count


def geometry(ctx, pair, steps):
    q = unique(ctx.store.by_kind(Quantity), "counted collection")
    require(q.occurrence is None and q.value > 0 and float(q.value).is_integer()
            and ctx.reg.word_in_category(q.verb, "state"), "an explicit lot is required")
    item = plain_holding(ctx, q)
    require(q.value > 1, "a plural reference requires a plural lot")
    attributes = [a for a in reversed(item.features.get("attributes", ()))
                  if not ctx.reg.word_in_category(a, "uniform_structure_descriptor")]
    require(" ".join([*attributes, q.measure]) == pair.entity and not item.features.get("owner"),
            "the legs belong to another class")
    law = unique((f for f in ctx.store.by_kind(Quantified) if f.cls == pair.entity and f.polarity
                  and current_source(f, ctx.reg)),
                 "shape law for that exact class")
    prop = ctx.query["property"]
    require(isinstance(law.pred, str), "a shape name is required")
    definition = ctx.reg.derived_attribute(law.pred, prop)
    require(definition and len(definition.inputs) == 2, "the shape does not establish this property")
    require(pair.value > 0 and pair.per_member > 0, "both sides must have positive length")
    values = [Measurement(pair.value, pair.measure), Measurement(pair.per_member, pair.container)]
    result = evaluate_property(ctx.reg, law.pred, prop, dict(zip(definition.inputs, values)),
                               ctx.log, output_unit=pair.measure)
    steps.append(step("derived-property", [law, pair, q], subject=pair.entity, shape=law.pred,
                      property=prop, unit=pair.measure, value=result.value))
    return multiply(ctx, result.value, q.value), pair.measure


def multiply(ctx, amount, count):
    return evaluate("amount * count", dict(amount=amount, count=count), ctx.log, source="uniform-measure")


def measured(ctx, row, steps):
    entity, item = ctx.query["entity"], ctx.query["measure"]
    require(row.entity == item and row.value > 0, "a positive mass for this collection is required")
    count, opening = current(ctx, entity, item)
    steps.append(opening)
    bound = bind_count_to_dimension(ctx.reg, value=row.value, lemma=row.measure,
                                    qualifier=None, label=None, read_names={"mass"})
    require(bound and bound[0] == "mass", "the measure is not a convertible mass")
    total = multiply(ctx, bound[1], count)
    unit = canonical_units(ctx.reg, {"mass"})["mass"]
    steps.append(step("combined-mass", [row], value=total, unit=unit))
    prop = ctx.query["property"]
    if ctx.reg.word_in_category(prop, "individual_mass_property"):
        return total, unit
    expr = ctx.reg.quantity_formulas.get(prop)
    require(expr, "no physical formula for that quantity")
    return evaluate(expr, {"mass": total}, ctx.log, source="physics"), ctx.query["weight_unit"]


def chemical(ctx, rows, steps, allocated):
    from .molar_mass import molar_mass
    content = rows["formula-content"]
    entity = ctx.query["entity"]
    if allocated:
        policy = rows["reference-allocation"]
        count = allocation(ctx, policy, entity, steps)
        outer = rows["uniform-content"]
        require(outer.entity == policy.measure and outer.measure == content.entity
                and float(outer.value).is_integer() and outer.value > 0, "incompatible nested lots")
        count = multiply(ctx, count, outer.value)
        steps.append(step("uniform-content", [outer], value=count, unit=outer.measure))
        formula = ctx.reg.chemical_formulas.get(ctx.query["material"])
    else:
        count, opening = current(ctx, entity, content.entity)
        steps.append(opening)
        formula = ctx.query["formula"]
    require(formula and formula == content.attribute, "different or unknown substance")
    amount = multiply(ctx, count, content.value)

    def convert(operation, amount):
        result = molar_mass(replace(ctx, query=dict(formula=formula, op=operation, amount=amount)))
        require(result.committed, result.reason)
        if result.proof:
            steps.extend(result.proof.steps)
        return result.value

    if ctx.reg.word_in_category(content.measure, "molar_mass_base_unit"):
        amount = convert("moles_from_grams", amount)
    else:
        require(ctx.reg.word_in_category(content.measure, "amount_of_substance_unit"),
                "the chemical amount has no supported unit")
    steps.append(step("chemical-amount", [content], substance=formula, value=amount, unit=ctx.query["unit"]))
    if allocated:
        return convert("weight_of_moles", amount), ctx.query["weight_unit"]
    return amount, ctx.query["unit"]


@consumer("uniform-measure", require_clean_store=True, batch_kinds=(
    "reference-allocation", "paired-lengths", "uniform-mass", "formula-content", "uniform-content",
),
    fact_kinds=(),
    selectors=(current,),
)
def uniform_measure(ctx):
    query = ctx.query
    steps = []
    evidence = ctx.store.by_kind(BatchEvidence)
    rows = {r.kind: r for r in evidence}
    try:
        require(len(evidence) == len(rows) and all(
            not (r.provenance.assumption or r.provenance.modal) and r.value >= 0 for r in evidence
        ), "competing or conditional measurements")
        op = query.get("operation")
        if op in ("specimen", "specimen-mass"):
            value, unit = specimen(ctx, rows["formula-content"], steps)
        elif op == "geometry":
            value, unit = geometry(ctx, rows["paired-lengths"], steps)
        elif op == "measured":
            value, unit = measured(ctx, rows["uniform-mass"], steps)
        elif op in ("chemical", "allocated"):
            value, unit = chemical(ctx, rows, steps, op == "allocated")
        else:
            policy = rows["reference-allocation"]
            require(query.get("verb") == policy.verb and query["measure"] == policy.measure
                    and not query.get("measure_qualifier"), "different allocation event or item")
            value = allocation(ctx, policy, query["entity"], steps)
            unit = policy.measure
        complete(ctx, steps)
        node = SemanticNode("uniform-measure", (("value", value), ("unit", unit)))
        label = unit if value == 1 else ctx.reg.singular_to_plural.get(unit, unit)
        return finish_batch_answer(ctx, evidence, value, f"{value:.12g} {label}", proof=AnswerProof(
            node, (*steps, ProofStep("uniform-measure", node))))
    except (Incomplete, KeyError, EvaluationError, PropertyError) as exc:
        return Answer("decline", None, f"incomplete measurement evidence ({exc})")
