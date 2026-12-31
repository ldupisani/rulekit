"""Replay curated evidence with one reader disabled. Never used by the solver."""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import asdict
import json
from pathlib import Path
import sys
from typing import Literal

from pydantic import Field
from ruamel.yaml import YAML

from ..data.project import load_project
from ..data.schemas import StrictModel
from ..generation.ask_coverage import AskCoverage, Expected
from ..generation.ask_verification import _same, compare_readings
from ..generation.reviews import _is_clean_valid_review, _is_resolved_review, read_review_history
from ..kernel.engine import solve


class Contrast(StrictModel):
    """A positive that needs this reader, or a required refusal it protects."""

    text: str = Field(min_length=1)
    expected: Expected | None
    without: Expected | None = None


class Overlaps(StrictModel):
    asks: dict[str, dict[str, list[Literal["same_contract", "same_value", "scope_changed"]]]]
    contrasts: dict[str, Contrast]
    # New sources are observations, never authorizations for equivalent proof.
    premises: dict[str, list[str]]
    premise_risks: dict[Literal["incomplete", "conflict"], list[str]]
    protected_declines: dict[str, list[str]]

    @classmethod
    def read(cls, root: Path):
        return cls.model_validate(YAML(typ="safe").load(root / "reader-overlaps.yaml"))


def _facts(result):
    # Dataclass repr/equality omit several scope fields. Keep those, sentence
    # identity and multiplicity. Report producer changes separately.
    rows = Counter()
    for fact in result.store.facts:
        data = asdict(fact)
        provenance = data.pop("provenance")
        provenance.pop("source")
        provenance.pop("decision_seq")
        rows[json.dumps([type(fact).__name__, data, provenance], sort_keys=True, default=str)] += 1
    return rows


def _value(result):
    return result.answer.value if result.answer.committed else None


def contrast_error(registry, reader, control):
    before = solve(control.text, registry, retain_ask=True)
    hit = before.matched_ask(registry)
    if not hit or hit[0].id != reader or not _same(_value(before), control.expected):
        return f"{reader}: contrast lost its primary reading"
    other = solve(control.text, registry.without_ask(reader))
    if _same(_value(other), _value(before)) or not _same(_value(other), control.without):
        return f"{reader}: contrast no longer demonstrates the recorded difference"
    return None


def _cases(project):
    coverage = AskCoverage.read(project.root)
    coverage.validate_inventory(project)
    for role, group in coverage.targets.items():
        for premise, targets in group.items():
            for target in targets:
                for text, expected in target.examples():
                    yield role, target.ask, premise, text, expected, {}
    for row in read_review_history(project, sys.maxsize):
        scenario = row.get("ask_scenario")
        if not scenario or _is_resolved_review(row) or not _is_clean_valid_review(row):
            continue
        context = {k: scenario.get(k) for k in ("reference_year", "interpretation")}
        answer = scenario["answer"]
        yield (row["id"], scenario["target_ask"], None, scenario["text"],
               answer["value"] if answer["committed"] else None, context)
        for text in (scenario.get("verification") or {}).get("declines", []):
            yield row["id"], scenario["target_ask"], None, text, None, context


def audit(project, contract):
    registry = project.registry
    counts = Counter()
    issues, observations = [], []
    pairs, sources, risks, protected = set(), set(), set(), set()
    for origin, ask, premise, text, expected, context in _cases(project):
        counts["examples"] += 1
        counts["coverage_examples" if premise else "review_examples"] += 1
        if expected is None:
            counts["required_declines"] += 1
        full = solve(text, registry, tracing=False, retain_ask=True, **context)
        primary = full.matched_ask(registry)
        if not _same(_value(full), expected) or (
            expected is not None and (not primary or primary[0].id != ask)
        ):
            issues.append(f"{origin} {ask}: baseline changed for {text}")
            continue
        for kind, reader in (("ask", ask), ("premise", premise)):
            if reader is None:
                continue
            view = registry.without_ask(reader) if kind == "ask" else registry.without_rule(reader)
            other = solve(text, view, tracing=False, retain_ask=True, **context)
            counts[kind + "_removals"] += 1
            if not other.answer.committed:
                continue
            hit = other.matched_ask(view)
            if not hit:
                issues.append(f"{origin} {reader}: commitment without a reader")
                continue
            added = sorted({f.provenance.source for f in other.store.facts}
                           - {f.provenance.source for f in full.store.facts})
            if expected is None:
                status = "lost_decline"
                if kind == "ask":
                    issues.append(f"{reader}: removing the ask bypasses a required decline for {text}")
                else:
                    protected.add((reader, text))
            else:
                comparison = compare_readings(full, primary, other, hit)
                status = comparison.status
                if kind == "ask":
                    pairs.add((reader, hit[0].id, status))
                    if status in {"conflict", "incomplete"}:
                        issues.append(f"{reader}: {status} after removal for {text}")
                else:
                    if status in {"conflict", "incomplete"}:
                        risks.add((reader, status))
                    if _same(expected, _value(other)):
                        sources.add((reader, tuple(added)))
            counts[kind + "_" + status] += 1
            observations.append(dict(
                origin=origin, kind=kind, reader=reader, text=text, status=status,
                alternative=hit[0].id, sources=added, facts_changed=_facts(full) != _facts(other),
                original_form=primary[0].question_form if primary else None,
                alternate_form=hit[0].question_form,
                original_query=primary[1] if primary else None, alternate_query=hit[1],
                before=_value(full), after=_value(other),
                differences=comparison.differences if expected is not None else [],
                deficiencies=list(other.deficiencies()),
            ))
    for name, seen, declared in (
        ("ask", pairs, {(a, b, status) for a, readers in contract.asks.items()
                        for b, statuses in readers.items() for status in statuses}),
        ("premise", sources, {(p, tuple(sorted(s))) for p, s in contract.premises.items()}),
        ("premise risk", risks, {(p, status) for status, rules in contract.premise_risks.items()
                                 for p in rules}),
        ("protected decline", protected, {(p, t) for p, texts in contract.protected_declines.items()
                                          for t in texts}),
    ):
        for item in sorted(declared ^ seen):
            issues.append(f"{name} {'new' if item in seen else 'stale'}: {item}")
    for reader in sorted(set(contract.asks) ^ set(contract.contrasts)):
        issues.append(f"{reader}: missing or stale contrast")
    for reader, control in contract.contrasts.items():
        if error := contrast_error(registry, reader, control):
            issues.append(error)
    return dict(counts=dict(counts), issues=issues, observations=observations)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, default=Path("projects/curated"))
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = audit(load_project(args.project), Overlaps.read(args.project))
    if args.output:
        args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False, default=str) + "\n")
    print(json.dumps(report["counts"], sort_keys=True))
    for issue in report["issues"]:
        print(issue)
    return int(bool(report["issues"]))


if __name__ == "__main__":
    raise SystemExit(main())
