"""Read-only removal controls for the Patterns workbench."""

from __future__ import annotations

from collections import Counter
from dataclasses import fields, is_dataclass
from itertools import islice

from ..generation.ask_generation import generate_ask_scenario
from ..generation.ask_verification import compare_readings
from ..generation.sample import generate_candidate
from ..kernel.engine import solve
from ..kernel.model import Provenance
from .evidence_usage import coverage_targets, same_expected


def _items(value):
    # Ignore producer bookkeeping but retain even compare=False fields,
    # including event attribution and temporal perspective.
    for field in fields(value):
        if isinstance(value, Provenance) and field.name in {"source", "decision_seq"}:
            continue
        yield field.name, getattr(value, field.name)


def _freeze(value):
    if is_dataclass(value):
        return type(value).__name__, tuple((k, _freeze(v)) for k, v in _items(value))
    if isinstance(value, dict):
        return frozenset((k, _freeze(v)) for k, v in value.items())
    if isinstance(value, (tuple, list)):
        return tuple(map(_freeze, value))
    if isinstance(value, (set, frozenset)):
        return frozenset(map(_freeze, value))
    return value


def _columns(facts, skip):
    """Explain changed fields, including individual event roles."""
    counts = Counter()
    for fact in facts:
        name = type(fact).__name__
        if name in skip:
            continue
        for field, value in _items(fact):
            if field != "provenance":
                counts[(f"{name}.{field}", _freeze(value))] += 1
                continue
            for key, item in _items(value):
                counts[(f"provenance.{key}", _freeze(item))] += 1
                if is_dataclass(item):
                    for role, binding in _items(item):
                        if binding is not None:
                            counts[(f"provenance.{key}.{role}", _freeze(binding))] += 1
    return counts


def evidence_changes(before, after) -> list[str]:
    """Compare whole fact multisets. Field counts alone would miss swapped bindings."""
    if Counter(map(_freeze, before)) == Counter(map(_freeze, after)):
        return []
    a, b = (Counter(type(f).__name__ for f in facts) for facts in (before, after))
    changed = {k for k in a.keys() | b.keys() if a[k] != b[k]}
    changes = [f"{k} count {a[k]} → {b[k]}" for k in sorted(changed)]
    # A missing fact would otherwise list every optional field as a difference.
    left, right = (_columns(facts, changed) for facts in (before, after))
    changes.extend(sorted({key for key, _ in (left - right) + (right - left)}))
    return changes or ["fact associations"]


def generate_specimen(project, entry, seed):
    """Return a complete replayable document, target sentence, and solve options."""
    if entry.kind == "premise":
        candidate = generate_candidate(project, rule_id=entry.id, seed=seed, generation_mode="strict")
        return (candidate.to_json()["text"], candidate.target_sentence_index, {},
                candidate.clean_reading)
    contextual = any(
        g.context_required or g.scenario or g.evidence_rules or g.evidence_plans
        for g in (form.generation for form in entry.rule.question_forms())
        if not g.recognition_only
    )
    scenario = generate_ask_scenario(
        project, ask_id=entry.id, seed=seed,
        scenario_mode="answerable" if contextual else "ask_only",
    )
    return (scenario.text, len(scenario.premises),
            dict(reference_year=scenario.reference_year, interpretation=scenario.interpretation), True)


def answer_change(original, control, reg, reduced):
    """Compare answer, query, scope, assumptions and proof, even for identical numbers."""
    match = original.matched_ask(reg)
    other = control.matched_ask(reduced)
    if not match:
        return ["no original reader"]
    if not other:
        return ["reader lost"]
    if not original.answer.committed or not control.answer.committed:
        if original.answer.committed:
            return ["answer lost"]
        return ["new commitment"] if control.answer.committed else ["no baseline answer"]
    comparison = compare_readings(original, match, control, other)
    changes = list(comparison.differences)
    if original.value != control.value:
        changes.append("value")
    if original.deficiencies() != control.deficiencies():
        changes.append("deficiencies")
    return changes


def coverage_checks(project, entry, reduced, *, limit=8):
    """Replay scoped downstream examples. Prefer one per target before variations."""
    rows, error = coverage_targets(project)
    targets = [t for rid, t in rows if (rid if entry.kind == "premise" else t.ask) == entry.id]
    examples = [(i, t.ask, text, expected, t.shared_source) for t in targets
                for i, (text, expected) in enumerate(t.examples())]
    results = []
    for _, ask, text, expected, shared_source in islice(sorted(examples, key=lambda row: row[0]), limit):
        original = solve(text, project.registry, retain_ask=True)
        control = solve(text, reduced, retain_ask=True)
        match = original.matched_ask(project.registry)
        # Negative controls may have no reader at all. Preserve that boundary.
        if expected is None and not original.answer.committed:
            changes = ["new commitment"] if control.answer.committed else []
            status = "changed" if changes else "preserved"
        elif (not original.answer.committed or not same_expected(original.value, expected)
              or not match or match[0].id != ask):
            changes = ["baseline reader or answer unavailable"]
            status = "inconclusive"
        else:
            changes = answer_change(original, control, project.registry, reduced)
            status = "changed" if changes else "preserved"
        results.append(dict(ask=ask, text=text, before=original.value, after=control.value,
                            status=status, changes=changes, shared_source=shared_source))
    return results, len(examples), error
