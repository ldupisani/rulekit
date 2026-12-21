"""Measure strict generation separately from declared availability and replay."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path

from ..data.project import Project, load_project
from ..generation import (
    GenerationError, generate_ask_scenario, generate_candidate,
    list_ask_availability, list_rule_availability,
)
from ..kernel.engine import solve
from ..kernel.patterns import match_ask

SEEDS = (17, 29, 43)


def _blocked(reasons):
    if any("span " in reason for reason in reasons):
        return "unsupported span"
    if any("filler" in reason for reason in reasons):
        return "missing vocabulary or fixtures"
    return "unsupported structure"


def inspect_target(project: Project, rule, item, seeds=SEEDS):
    """An availability entry permits sampling. Only ordinary reads certify it."""
    question = hasattr(item, "supported_modes")
    row = {"id": item.id, "kind": "ask" if question else "premise",
           "reasons": list(item.blockers), "samples": 0}
    if question:
        row["modes"] = item.supported_modes
        if rule.generation.context_required or (item.supported_modes and not item.supported):
            return dict(row, status="contextual")
    elif item.generation != "premise":
        return dict(row, status=item.generation)
    if not item.supported:
        return dict(row, status=_blocked(item.blockers))
    for seed in seeds:
        try:
            if question:
                example = generate_ask_scenario(project, ask_id=item.id, seed=seed)
                result = solve(example.question, project.registry, tracing=False)
                hit = match_ask(result.question, project.registry, store=result.store)
                selected = hit is not None and (hit[0].id, hit[0].question_form) == (
                    item.id, example.ask_form or "default",
                )
                issues = result.question.deficiencies()
            else:
                example = generate_candidate(project, rule_id=item.id, seed=seed, generation_mode="strict")
                selected = example.target_status == "matched"
                issues = list(dict.fromkeys((*example.deficiencies, *example.grammar_deficiencies)))
                if not example.clean_reading and not issues:
                    issues.append("collision, relaxation or incomplete match")
            row["samples"] += 1
            if not selected or issues:
                return dict(row, status="unresolved obligations" if selected else "target lost",
                            seed=seed, reasons=issues or ["another rule won"])
        except GenerationError as exc:
            return dict(row, status="realization failed", seed=seed, reasons=[str(exc)])
    return dict(row, status="clean")


def audit(project: Project, pack: str):
    root = next((p.root.resolve() for p in project.packs if p.name == pack), None)
    if root is None:
        raise ValueError(f"unknown pack {pack!r}")
    for objects, sources, listing in (
        (project.registry.rules, project.source_index.rules, list_rule_availability),
        (project.registry.asks, project.source_index.asks, list_ask_availability),
    ):
        by_id = {obj.id: obj for obj in objects}
        for item in listing(project):
            if item.id in sources and sources[item.id].path.resolve().is_relative_to(root):
                yield inspect_target(project, by_id[item.id], item)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--pack", required=True)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    rows = list(audit(load_project(args.project), args.pack))
    if args.json:
        print(json.dumps(rows, indent=2))
    else:
        for kind in ("premise", "ask"):
            print(kind, dict(Counter(row["status"] for row in rows if row["kind"] == kind)))


if __name__ == "__main__":
    main()
