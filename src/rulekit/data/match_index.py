"""Necessary conditions for recognition. These indexes contain no reading state."""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from types import MappingProxyType
from typing import Mapping

from .schemas import MatchToken, PatternRule


def _sequence(rule, question):
    seq = rule.match.get("question") if question else None
    seq = seq or rule.match.get("sentence")
    # Multi-sentence readers are handled at document level.
    return None if seq and isinstance(seq[0], list) else seq


def _enumerations(seq):
    found = {}
    pending = list(seq)
    while pending:
        token = pending.pop()
        if token.enumeration_cat:
            found[token.slot] = token
        pending.extend(token.opt or ())
    return MappingProxyType(found)


def scan_premises(rules, phase, question, folds):
    """Independent linear reference path for the equivalence benchmark."""
    for rule in rules:
        if rule.phase != phase:
            continue
        seq = _sequence(rule, question)
        if seq is None or any(t.lit is not None and folds.isdisjoint(t.lit_options) for t in seq):
            continue
        yield rule, seq, _enumerations(seq)


@dataclass(frozen=True)
class _Plan:
    rule: PatternRule
    tokens: list[MatchToken]
    enumerations: Mapping[str, MatchToken]
    required: tuple[frozenset[str], ...]


@dataclass(frozen=True)
class PremiseIndex:
    plans: tuple[_Plan, ...]
    triggers: Mapping[tuple[str, bool, str | None], tuple[int, ...]]
    excluded: frozenset[str] = frozenset()

    def without(self, rule_id):
        return replace(self, excluded=self.excluded | {rule_id})

    @classmethod
    def compile(cls, rules):
        plans = []
        uses = []
        frequency = Counter()
        for rule in rules:
            for question in (False, True):
                seq = _sequence(rule, question)
                if seq is None:
                    continue
                if not plans or plans[-1].rule is not rule or plans[-1].tokens is not seq:
                    required = tuple(frozenset(t.lit_options) for t in seq if t.lit is not None)
                    if seq and seq[0].syntax:
                        required = (frozenset({("\0syntax", seq[0].slot)}),)
                    frequency.update(word for group in required for word in group)
                    plans.append(_Plan(rule, seq, _enumerations(seq), required))
                uses.append((rule.phase, question, len(plans) - 1))
        buckets = defaultdict(list)
        for phase, question, index in uses:
            # Route through every alternative of one selective mandatory group.
            # No mandatory literals means the rule must always compete.
            group = min(plans[index].required, default=(None,),
                        key=lambda options: sum(frequency[w] for w in options))
            for word in group:
                buckets[phase, question, word].append(index)
        return cls(tuple(plans), MappingProxyType({k: tuple(v) for k, v in buckets.items()}))

    def candidates(self, phase, question, folds):
        eligible = set(self.triggers.get((phase, question, None), ()))
        for word in folds:
            eligible.update(self.triggers.get((phase, question, word), ()))
        for index in sorted(eligible):  # original order, including ties and shadowed readers
            plan = self.plans[index]
            if plan.rule.id in self.excluded:
                continue
            if all(not group.isdisjoint(folds) for group in plan.required):
                yield plan.rule, plan.tokens, plan.enumerations


@dataclass(frozen=True)
class StartLimits:
    sequence: list[MatchToken]  # Keep identities live across filtered registry views.
    minimum: int
    anchored: bool
    literals: tuple[str, ...]


def start_limits(rules, forms):
    """Only compiled sequences. Caller-created fragments keep unrestricted search."""
    limits = {}
    for rule in (*rules, *forms):
        for seq in rule.match.values():
            if not seq or isinstance(seq[0], list) or any(t.context_role or t.lookahead for t in seq):
                continue
            # A mandatory span must consume at least one unit. Optional groups
            # contribute zero, even when they contain mandatory literals.
            first = seq[0]
            literals = first.lit_options if (
                first.lit is not None and first.opt is None and not first.possessed and not first.span
            ) else ()
            limits[id(seq)] = StartLimits(
                seq, sum(t.opt is None for t in seq), bool(first.at_start and first.opt is None), literals,
            )
    return MappingProxyType(limits)
