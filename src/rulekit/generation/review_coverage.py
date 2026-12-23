"""Rule-level review reporting for Designer and the generation workbench.

A rule is a navigation unit. Only an exact saved example can supply evidence
for a variation. The report never changes the pool of reusable judgments.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Any

from ..data.project import Project
from .ask_generation import list_ask_availability
from .constraints import list_rule_availability
from .fillers import _leaf_tokens, _load_fixtures
from .reviews import (
    HISTORICAL_REPLAYS, PASSING_REPLAYS, review_attention_reasons,
    review_evidence_snapshot, review_target,
)


def _by_rule(groups, target_field):
    grouped = defaultdict(list)
    for group in groups:
        grouped[group[target_field]].append(group)
    return grouped


def _optional_slots(forms):
    """Report the current grammar separately from the saved binding values."""
    slots = set()
    for form in forms:
        for tokens in form.match.values():
            for sequence in (tokens if tokens and isinstance(tokens[0], list) else [tokens]):
                slots.update(
                    token.slot for _, token, parents in _leaf_tokens(sequence)
                    if token.slot and parents
                )
    return sorted(slots)


def _example(review):
    """An immutable snapshot for inspection, never a freshly inferred context."""
    result = {
        key: review[key] for key in (
            "id", "review_status", "verdict", "sentence", "context_before", "context_after",
            "requested_bindings", "note", "resolution_note", "resolves", "updates_review_id",
            "earlier_review_ids",
            "naturalness", "interpretation_judgment", "result_judgment",
        ) if review.get(key)
    }
    result["issues"] = [reason["detail"] for reason in review_attention_reasons(review)]
    if review.get("ask_scenario"):
        result["scenario"] = review["ask_scenario"]
    snapshot = review.get("premise_evidence")
    if snapshot:
        result["target_units"] = snapshot.get("target_units", [])
        result["target_bindings"] = snapshot.get("target_bindings", {})
        result["facts"] = [
            {k: fact[k] for k in ("type", "sentence", "source", "fields", "scope", "attribution")
             if k in fact}
            for fact in snapshot.get("facts", [])
        ]
    return result


def _rule_row(target, variants, *, generation, supported=False, blockers=(), diagnostic=None, forms=()):
    active = [g for g in variants if g["replay_status"] not in HISTORICAL_REPLAYS]
    passed = sum(g["replay_status"] in PASSING_REPLAYS for g in active)
    statuses = Counter(s for g in variants for s in g["review_statuses"].values())
    if generation is None:
        status = "former_rule"
    elif statuses["regressed"]:
        status = "regressed"
    elif diagnostic or generation == "safety":
        status = "intentional_diagnostic"
    elif generation == "reader-only":
        status = "reader_only"
    elif not passed:
        status = "unvalidated"
    elif passed < len(active) or statuses["unvalidated"]:
        status = "partially_validated"
    else:
        status = "validated"
    return {
        "id": target, "generation": generation, "status": status,
        "supported": supported, "blockers": list(blockers),
        "diagnostic": diagnostic,
        "optional_slots": _optional_slots(forms),
        "signatures": [g["signature"] for g in variants],
        "active_count": len(active), "validated_count": passed,
        "issue_count": statuses["unvalidated"] + statuses["regressed"],
        "archived_count": sum(statuses[key] for key in HISTORICAL_REPLAYS),
    }


def _linked_examples(reviews):
    """Show both directions of an explicit link without transferring validation."""
    examples = {r["id"]: _example(r) for r in reviews}
    by_id = {
        key: r for r in reviews
        for key in (r["id"], r.get("resolves"), *r.get("earlier_review_ids", ())) if key
    }
    linked = set()

    def connect(old, new, forward, backward):
        if not old or not new or old is new or review_target(old) != review_target(new):
            return
        pair = (old["id"], new["id"])
        if pair in linked:
            return
        linked.add(pair)
        for source, target, relation in (old, new, forward), (new, old, backward):
            examples[source["id"]].setdefault("links", []).append({
                "relation": relation, "id": target["id"],
            })

    for r in reviews:
        connect(r, by_id.get(r.get("replacement_review_id")), "Replaced by", "Replaces")
    for r in reviews:
        connect(by_id.get(r.get("updates_review_id")), r, "Updated by", "Updates")
    # An older resolution may cite a review in prose. A citation alone
    # never establishes a replacement, even if that review is positive.
    for r in reviews:
        for ref in re.findall(r"\brev-[0-9a-f]{16}\b", r.get("resolution_note") or ""):
            connect(r, by_id.get(ref), "Resolution cites", "Cited by")
    return examples


def _coverage(rules, reviews, former):
    return {
        "rules": sorted(rules, key=lambda rule: rule["id"]),
        "former_rules": [_rule_row(target, groups, generation=None)
                         for target, groups in sorted(former.items())],
        "examples": _linked_examples(reviews),
        "summary": {
            "total": len(rules),
            "statuses": dict(Counter(row["status"] for row in rules)),
            "with_evidence": sum(row["validated_count"] > 0 for row in rules),
            "never_reviewed": sum(not row["signatures"] for row in rules),
            "active_variations": sum(row["active_count"] for row in rules),
            "validated_variations": sum(row["validated_count"] for row in rules),
            "archived_reviews": sum(row["archived_count"] for row in rules),
        },
    }


def _premise_coverage(project, groups, reviews):
    diagnostics = dict(_load_fixtures(project.root).review_diagnostics)
    available = {item.id: item for item in list_rule_availability(project)}
    remaining = _by_rule(groups, "target_rule")
    rows = []
    for rule in project.registry.rules:
        item = available[rule.id]
        rows.append(_rule_row(
            rule.id, remaining.pop(rule.id, ()), generation=item.generation,
            supported=item.supported, blockers=item.blockers,
            forms=[rule], diagnostic=diagnostics.get(rule.id),
        ))
    return _coverage(rows, reviews, remaining)


def _ask_coverage(project, groups, reviews):
    remaining = _by_rule(groups, "target_ask")
    available = {item.id: item for item in list_ask_availability(project)}
    rows = []
    for ask in project.registry.asks:
        item = available[ask.id]
        variants = remaining.pop(ask.id, ())
        # Standalone generation may be unavailable even though a preceding
        # premise or an explicit interpretation can make a scenario possible.
        supported = bool(item.supported_modes or any(
            choice["supported_modes"] for choice in item.interpretations
        ))
        row = _rule_row(
            ask.id, variants, generation="ask" if item.supported else "contextual" if supported else "ask",
            supported=supported, blockers=item.blockers, forms=ask.question_forms(),
        )
        row.update(
            supported_modes=list(item.supported_modes),
            interpretations=list(item.interpretations),
            standalone_supported=item.supported,
        )
        rows.append(row)
    return _coverage(rows, reviews, remaining)


def review_evidence(project: Project) -> dict[str, Any]:
    """Keep the existing signature-level contracts available to API clients."""
    ask, ask_rows, premise, premise_rows = review_evidence_snapshot(project)
    return {
        **ask,
        "ask_summary": ask["summary"],
        "premise_summary": premise["summary"],
        "premise_targets": premise["targets"],
        "premise_groups": premise["groups"],
        "premise_coverage": _premise_coverage(project, premise["groups"], premise_rows),
        "ask_coverage": _ask_coverage(project, ask["groups"], ask_rows),
    }
