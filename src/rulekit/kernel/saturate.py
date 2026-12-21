"""Saturation: close the fact store under synthesizer rules, to a fixpoint.

Generality lives here (the #312 lesson): extraction stays tight, derivation
composes. Data synth rules are datalog-ish (unify fact shapes, emit a new
fact); algorithmic synthesizers (affine chains, partitions) are Python
plugins registered in PLUGINS with declared reads/emits.

Monotone by construction: a synthesizer only emits, never retracts, and an
`unless` clause blocks overwriting — so the fixpoint terminates (the store
dedupes; each round must add a fact or we stop). A hard cap backstops it.
"""

from __future__ import annotations
from .reference_identity import ReferenceIdentity, reference_pool, resolve_reference, scope_reference_store

import itertools
from dataclasses import dataclass, replace
from typing import Callable, Protocol

from ..data.registry import Registry
from ..data.schemas import SynthRule
from . import deixis
from .evaluate import ArithmeticLog, EvaluationError, evaluate
from .facts import FactStore
from .text_evidence import text_evidence
from .model import (
    Alias,
    AnchorQuantity,
    Atom,
    BoundedActivityInquiry,
    ClassRefinement,
    CollectionContext,
    Conditional,
    ContainerContent,
    Disjunction,
    EnumeratedDisjunction,
    Fact,
    Goal,
    GroupTotal,
    MeasuredContentChange,
    Membership,
    PartitionAggregateShare,
    PartitionQuantity,
    Predication,
    Price,
    Provenance,
    Quantity,
    Quantified,
    QuantifiedAdjustment,
    QuantifiedQuantity,
    Relation,
    TotalityTransfer,
    TotalityEvent,
    VerbalRelation,
)

# Direct top-level imports (session-4 refactor, step C): these five used to be
# DEFERRED function-local imports of `answer`, working around the import cycle
# that existed while the fold helpers lived inside answer.py. The folds now
# live in `totals` (which imports `answer` one-way, never back), so the
# workaround is gone with the cycle.
from .models.logic import DATED_LOGIC
from .measures import _resolve_measure, _resolve_measure_against
from .temporal import TIMELESS, normalize_perspective, perspectives_match
from .totals import _entity_total, _sign

MAX_ROUNDS = 50

_FIELD_ALIASES = {"entity", "measure", "value", "verb", "subject", "standard",
                  "subject_owner", "standard_owner",
                  "factor", "offset", "part", "whole", "fraction", "member",
                  "collection", "earlier", "later", "polarity", "dobj", "time",
                  "cls", "pred"}


class Synthesizer(Protocol):
    def __call__(self, store: FactStore, reg: Registry, log: ArithmeticLog) -> list[Fact]: ...


def _is_var(v: object) -> bool:
    return isinstance(v, str) and v[:1].isupper() and v.replace("_", "").isalnum()


def _unify_shape(shape_fields: dict, fact: Fact, env: dict) -> dict | None:
    out = dict(env)
    for key, pattern in shape_fields.items():
        if not hasattr(fact, key):
            return None
        actual = getattr(fact, key)
        if _is_var(pattern):
            if pattern in out and out[pattern] != actual:
                return None
            out[pattern] = actual
        elif pattern != actual:
            return None
    return out


def _apply_synth_rule(
    rule: SynthRule, store: FactStore, reg: Registry, log: ArithmeticLog
) -> list[Fact]:
    from .patterns import _FACT_CLASSES  # shared fact-kind table

    emitted: list[Fact] = []
    # kinds resolve through the SAME table the emit side uses — the previous
    # lowercased-class-name convention silently matched nothing for any
    # multi-word kind (QuantifiedDisjunction != 'quantified_disjunction'),
    # which read as a clean 0 SOLVED instead of an error
    kind_facts = {
        shape.fact: [
            f for f in store.facts if type(f) is _FACT_CLASSES.get(shape.fact)
        ]
        for shape in itertools.chain(rule.when, rule.unless)
    }
    # join the `when` clauses over all combinations (stores are small)
    envs: list[tuple[dict, tuple[Fact, ...]]] = [({}, ())]
    for shape in rule.when:
        nxt: list[tuple[dict, tuple[Fact, ...]]] = []
        for env, matched in envs:
            for fact in kind_facts[shape.fact]:
                unified = _unify_shape(shape.bindings(), fact, env)
                if unified is not None:
                    nxt.append((unified, (*matched, fact)))
        envs = nxt
        if not envs:
            return []
    for env, matched in envs:
        # A name may identify the same entity under a former alias. Only
        # state evidence dates a conclusion about that entity. Undated
        # universals supply a relation, never a new time for its witness.
        periods = {f.provenance.temporal_perspective for f in matched
                   if isinstance(f, DATED_LOGIC)
                   and f.provenance.temporal_perspective not in (None, TIMELESS)}
        if len(periods) > 1:
            continue
        period = next(iter(periods), None)
        if period is None and any(f.provenance.temporal_perspective == TIMELESS for f in matched):
            period = TIMELESS
        blocked = False
        for shape in rule.unless:
            for fact in kind_facts[shape.fact]:
                if (isinstance(fact, DATED_LOGIC)
                        and fact.provenance.temporal_perspective != period):
                    continue
                if _unify_shape(shape.bindings(), fact, env) is not None:
                    blocked = True
                    break
            if blocked:
                break
        if blocked:
            continue
        for shape in rule.emit:
            cls = _FACT_CLASSES[shape.fact]
            kwargs = {}
            ok = True
            for key, pattern in shape.bindings().items():
                if _is_var(pattern):
                    kwargs[key] = env.get(pattern)
                    if kwargs[key] is None:
                        ok = False
                elif isinstance(pattern, str) and any(op in pattern for op in "+-*/") :
                    # arithmetic over bound numeric variables
                    numeric_env = {k: v for k, v in env.items() if isinstance(v, (int, float))}
                    try:
                        kwargs[key] = evaluate(pattern, numeric_env, log, source=rule.id)
                    except EvaluationError:
                        ok = False
                else:
                    kwargs[key] = pattern
            if ok:
                provenance = Provenance(
                    source=rule.id, sentence=-1,
                    temporal_perspective=period if cls in DATED_LOGIC else None,
                    assumption=any(f.provenance.assumption for f in matched),
                )
                # Copying a predicate between names must not upgrade an
                # indefinite witness to a definite one or shed its site.
                if cls is Atom and any(isinstance(f, Alias) for f in matched):
                    original = next((f for f in matched if isinstance(f, Atom)), None)
                    if original is not None:
                        kwargs = {**{key: getattr(original, key) for key in
                                     ("indef_obj", "definite_tails", "role", "site", "area", "site_relation")}, **kwargs}
                derived = cls(provenance=provenance, **kwargs)
                log.record_derivation(derived, matched, rule.id)
                emitted.append(derived)
    return emitted



# -- algorithmic plugins (extracted into kernel/synthesizers/) ----------------

from .synthesizers import (  # noqa: E402,F401
    PLUGINS,
    _ACTIVE_MEASURED_CONTAINER,
    _ANAPHOR_PRICE_STANDARD,
    _ANAPHOR_QUANTITY_STANDARD,
    _ELIDED_STANDARD,
    _GOAL_STANDARD,
    _anchor_quantity_synth,
    _bare_age_anchor_synth,
    _base_collection_measure,
    _class_refinement_synth,
    _class_scope_compatible,
    _complement_word,
    _container_contents_synth,
    _container_totality_transfer_synth,
    _declared_refinement,
    _distributive_container_total_synth,
    _distributive_rate_source,
    _enumeration_elimination_synth,
    _fraction_synth,
    _goal_progress_synth,
    _goal_relation_synth,
    _known_collection_measures,
    _measured_container_content_synth,
    _name_head_sortal_synth,
    _name_prefix_alias_synth,
    _partition_aggregate_share_synth,
    _partition_attribute_quantity_synth,
    _partition_complement_synth,
    _partition_membership_synth,
    _partition_synth,
    _pool_before,
    _quantified_quantity_materialization_synth,
    _ratio_split_synth,
    _relations_synth,
    _resolve_collection_holder,
    _resolve_collection_measure,
    _resolve_sequential_population,
    _rest_synth,
    _sequential_partition_complement_synth,
    _sequential_partition_join_synth,
    _sequential_partition_prefix_join_synth,
    _sequential_partition_synth,
    _subject_role_derivation_synth,
    _sum_constraint_synth,
    _totality_event_synth,
    _unqualified_entity,
)


def saturate(store: FactStore, reg: Registry, log: ArithmeticLog) -> FactStore:
    for _round in range(MAX_ROUNDS):
        before = len(store.facts)
        for rule in reg.synth_rules:  # sorted by id — deterministic
            for fact in _apply_synth_rule(rule, store, reg, log):
                store.admit(fact)
        for name in sorted(PLUGINS):
            for fact in PLUGINS[name](store, reg, log):
                store.admit(fact)
        if len(store.facts) == before:
            return store
    raise RuntimeError(f"saturation did not reach a fixpoint in {MAX_ROUNDS} rounds")
