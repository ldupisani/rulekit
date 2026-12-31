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
from ..generation.ask_generation import _answer_json, _json_value
from ..generation.calculations import ask_availability
from ..generation.catalogue import Catalogue
from ..generation.diversity import SEEDS, summary
from ..kernel.engine import solve
from ..kernel.patterns import interpreted_query, match_ask


def diversity_regressions(rows, baseline):
    """Compare reviewed forms separately. Another form cannot cover a lost variation."""
    totals = summary(rows)
    if list(SEEDS) != baseline["seeds"]:
        yield "The configured seeds differ from the reviewed baseline"
    for metric, minimum in baseline["minimum"].items():
        if totals[metric] < minimum:
            yield f"{metric} fell to {totals[metric]} (minimum {minimum})"
    if totals["single_document_forms"] > baseline["max_single_document_forms"]:
        yield f"{totals['single_document_forms']} generation paths have only one document"
    # A single surface may project a value from different mathematical objects.
    # Preserve its established baseline on the unspecialized reading only.
    present = {(row["ask"], row["form"], row.get("generation_path")): row for row in rows}
    if len(present) != len(rows):
        yield "Duplicate ask form and generation path"
    defaults = {(a, f): row for (a, f, path), row in present.items()
                if not path or row["operation"] == f.partition(".")[0]}
    def check(row, label, counts):
        if row is None:
            yield f"{label} disappeared"
            return
        for metric, minimum in zip(baseline["axes"], counts, strict=True):
            if row[metric] < minimum:
                yield f"{label} {metric} fell to {row[metric]} (minimum {minimum})"

    for ask, forms in baseline["forms"].items():
        for form, counts in forms.items():
            yield from check(defaults.get((ask, form)), f"{ask} {form}", counts)
    for ask, forms in baseline.get("paths", {}).items():
        for form, paths in forms.items():
            for path, counts in paths.items():
                yield from check(present.get((ask, form, path)), f"{ask} {form} {path}", counts)
    for row in rows:
        if ([t["seed"] for t in row["trials"]] != list(SEEDS)
                or any(not t.get("verified_review") or not t["answered"] for t in row["trials"])):
            path = f" {row['generation_path']}" if row.get("generation_path") else ""
            yield f"{row['ask']} {row['form']}{path} lacks a verified trial for each seed"


def _blocked(reasons):
    if any("span " in reason for reason in reasons):
        return "unsupported span"
    if any("filler" in reason for reason in reasons):
        return "missing vocabulary or fixtures"
    return "unsupported structure"


def _question_read(project, example):
    result = solve(example.text, project.registry, tracing=False, interpretation=example.interpretation,
                   reference_year=example.reference_year)
    if result.question is None:
        return result, False
    hit = match_ask(result.question, project.registry, store=result.store)
    if not hit or (hit[0].id, hit[0].question_form) != (example.target_ask, example.ask_form or "default"):
        return result, False
    choice = result.answer.clarification
    if example.interpretation and (not choice or choice.selected != example.interpretation):
        return result, False
    query = interpreted_query(hit[1], example.interpretation)
    return result, _json_value(query) == example.query


def _confirmed_evidence(project, ask_id, interpretation, seed):
    supported = generate_ask_scenario(
        project, ask_id=ask_id, seed=seed, scenario_mode="answerable", interpretation=interpretation,
    )
    result, retained = _question_read(project, supported)
    if (not retained or result.question.deficiencies() or not result.answer.committed
            or not supported.premises or not supported.minimal):
        return None
    missing = generate_ask_scenario(
        project, ask_id=ask_id, seed=seed, scenario_mode="missing_evidence",
        interpretation=interpretation, locked_bindings=supported.requested_bindings,
    )
    result, retained = _question_read(project, missing)
    if (not retained or result.question.deficiencies() or result.answer.committed
            or missing.question != supported.question or missing.query != supported.query):
        return None
    return len(supported.premises)


def _calculation_trials(project, item, seeds):
    """Audit each selected production independently, without drawing from reviews."""
    reduced = project.registry.without_ask(item.id)
    for form in (dict(f, **path) for f in item.forms for path in f.get("paths", [{}])):
        for mode in form["supported_modes"]:
            if mode == "validated_premises":
                continue
            for seed in seeds:
                row = dict(id=item.id, form=form["id"], seed=seed, strategy=form["scope"], mode=mode)
                if form.get("generation_path"):
                    row.update(operation=form["operation"], generation_path=form["generation_path"])
                try:
                    example = generate_ask_scenario(
                        project, ask_id=item.id, ask_form=form["id"], seed=seed, scenario_mode=mode,
                        generation_path=form.get("generation_path"),
                    )
                except GenerationError as exc:
                    yield dict(row, status="generation failed", reason=str(exc))
                    continue
                result, retained = _question_read(project, example)
                answer = result.answer
                row.update(checks=example.search_attempts, statements=len(example.premises),
                           minimal=example.minimal, question_status=result.question_status(),
                           assumptions=[a.id for a in answer.assumptions])
                if (not retained or result.deficiencies()
                        or (answer.committed and form.get("generation_path")
                            and answer.calculation_operation != form["operation"])
                        or any(example.answer.get(k) != v for k, v in _answer_json(answer)[0].items())
                        or (mode == "answerable" and not (answer.committed and example.minimal and answer.proof))
                        or (mode == "missing_evidence" and (answer.committed or answer.clarification))
                        or (mode == "ask_only" and (example.premises or
                            bool(answer.clarification) != form["clarification"]))):
                    yield dict(row, status="replay failed")
                    continue
                alternate = solve(example.text, reduced, tracing=False, retain_ask=True,
                                  reference_year=example.reference_year)
                if alternate.answer.committed:
                    hit = alternate.matched_ask(reduced)
                    if (not hit or not answer.committed or alternate.value != result.value
                            or alternate.answer.calculation_operation != answer.calculation_operation
                            or alternate.answer.structured != answer.structured):
                        yield dict(row, status="conflicting fallback")
                        continue
                    row["shared_with"] = hit[0].id
                yield dict(row, status="clean")


def inspect_scenarios(project: Project, seeds=SEEDS):
    """Measure fresh generation without opening reviews or asserting correctness.

    Report every seed, including failure reasons. Independent arithmetic,
    assumptions and scope controls live in test_scoped_ask_plans.py.
    """
    for item in ask_availability(project):
        yield from _calculation_trials(project, item, seeds)
    for ask in project.registry.ask_forms:
        plan = ask.generation.scenario
        if not plan:
            continue
        reduced = project.registry.without_ask(ask.id)
        for seed in seeds:
            row = {"id": ask.id, "form": ask.question_form, "seed": seed,
                   "strategy": "self-contained" if plan.self_contained else "operands" if plan.operands else "premises"}
            try:
                example = generate_ask_scenario(
                    project, ask_id=ask.id, ask_form=ask.question_form, seed=seed, scenario_mode="answerable",
                )
            except GenerationError as exc:
                yield dict(row, status="generation failed", reason=str(exc), diagnostics=exc.diagnostics)
                continue
            result, retained = _question_read(project, example)
            row.update(checks=example.search_attempts, attempts=example.attempts,
                       statements=len(example.premises), minimal=example.minimal,
                       question_status=result.question_status(),
                       assumptions=[a.id for a in result.answer.assumptions])
            if (not retained or result.deficiencies() or not result.answer.committed
                    or not example.minimal or result.value != example.answer["value"]
                    or len(example.premises) + len(result.assumptions)
                    != sum(not step.continuation for step in plan.steps)):
                yield dict(row, status="replay failed")
                continue
            alternate = solve(example.text, reduced, tracing=False, retain_ask=True,
                              reference_year=example.reference_year, interpretation=example.interpretation)
            if alternate.answer.committed:
                hit = alternate.matched_ask(reduced)
                if not hit or alternate.value != result.value:
                    yield dict(row, status="conflicting fallback")
                    continue
                row["shared_with"] = hit[0].id
            yield dict(row, status="clean")


def inspect_target(project: Project, rule, item, seeds=SEEDS):
    """An availability entry permits sampling. Only ordinary reads certify it."""
    question = hasattr(item, "supported_modes")
    row = {"id": item.id, "kind": "ask" if question else "premise",
           "reasons": list(item.blockers), "samples": 0}
    if question:
        row["modes"] = item.supported_modes
        if item.evidence_strategy == "typed":
            trials = list(_calculation_trials(project, item, seeds))
            failures = [r for r in trials if r["status"] != "clean"]
            if not trials:
                return dict(row, status=_blocked(item.blockers))
            return dict(row, samples=len(trials), failures=failures,
                        status=failures[0]["status"] if failures else "clean")
        if item.contextual_forms:
            row["contextual_forms"] = item.contextual_forms
        if item.supported_modes and not item.supported:
            return dict(row, status="contextual")
    elif item.generation != "premise" and item.id not in Catalogue(project.registry).declarations:
        return dict(row, status=item.generation)
    if not item.supported:
        return dict(row, status=_blocked(item.blockers))
    co_emissions = set()
    for seed in seeds:
        try:
            if question:
                example = generate_ask_scenario(project, ask_id=item.id, seed=seed)
                result, selected = _question_read(project, example)
                if result.question is None:
                    return dict(row, status="missing question", seed=seed,
                                reasons=[result.answer.reason], samples=row["samples"] + 1)
                issues = result.question.deficiencies()
                if selected and not issues and rule.interpretations:
                    choice = result.answer.clarification
                    if (result.answer.committed or choice is None or choice.selected is not None
                            or [o.id for o in choice.options] != [o.id for o in rule.interpretations]):
                        return dict(row, status="interpretation lost", seed=seed)
                    planned = {plan.interpretation for plan in rule.generation.evidence_plans}
                    for option in choice.options:
                        if option.id in planned:
                            count = _confirmed_evidence(project, item.id, option.id, seed)
                            if count is None:
                                return dict(row, status="evidence failed", seed=seed,
                                            interpretation=option.id)
                            row.setdefault("confirmed_evidence", {}).setdefault(option.id, []).append(count)
                elif selected and not issues and rule.generation.evidence_plans:
                    if result.answer.committed:
                        return dict(row, status="unsupported commitment", seed=seed)
                    supported = generate_ask_scenario(
                        project, ask_id=item.id, seed=seed, scenario_mode="answerable",
                    )
                    answer, retained = _question_read(project, supported)
                    if (not retained or answer.question.deficiencies() or not answer.answer.committed
                            or not supported.premises or not supported.minimal):
                        return dict(row, status="evidence failed", seed=seed)
                    row["evidence"] = "minimal"
            else:
                example = generate_candidate(project, rule_id=item.id, seed=seed, generation_mode="strict")
                selected = example.target_status == "matched"
                co_emissions.update(f["source"] for f in example.facts if f["source"] != item.id)
                issues = list(dict.fromkeys((*example.deficiencies, *example.grammar_deficiencies)))
                if not example.clean_reading and not issues:
                    issues.append("collision, relaxation or incomplete match")
            row["samples"] += 1
            if not selected or issues:
                return dict(row, status="unresolved obligations" if selected else "target lost",
                            seed=seed, reasons=issues or ["another rule won"])
        except GenerationError as exc:
            return dict(row, status="realization failed", seed=seed, reasons=[str(exc)])
    if co_emissions:
        row["co_emissions"] = sorted(co_emissions)
    return dict(row, status="clarification" if question and rule.interpretations else "clean")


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
                yield inspect_target(project, by_id.get(item.id), item)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True, type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--pack")
    mode.add_argument("--scenarios", action="store_true", help="Audit linked and question-local plans")
    mode.add_argument("--worklist", action="store_true", help="List distinct calculation evidence drafts by batch")
    mode.add_argument("--compositions", action="store_true", help="Check reviewed combinations independently by form")
    parser.add_argument("--exhaustive", action="store_true",
                        help="Replay every compatible reviewed combination and its finite question inputs")
    parser.add_argument("--require-diversity", action="store_true",
                        help="Require exact verification and the project's reviewed diversity floors")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if args.exhaustive and not args.compositions:
        parser.error("--exhaustive needs --compositions")
    if args.require_diversity and not args.compositions:
        parser.error("--require-diversity needs --compositions")
    project = load_project(args.project)
    if args.worklist:
        from ..generation.evidence_worklist import evidence_worklist

        report = evidence_worklist(project)
        print(json.dumps(report if args.json else dict(
            batches=dict(Counter(row["batch"] for row in report["drafts"])),
            paths=len(report["paths"]), reviewed=report["reviewed"],
            distinct_paths=len({(p["ask"], p["form"], p["path"]) for p in report["paths"]}),
            distinct_documents=len({p["text"] for p in report["paths"]}),
            contextual=sum(bool(r.get("dependencies")) for r in report["drafts"]),
            verified_paths=sum(bool(p["verified_review"]) for p in report["paths"]),
        ), indent=2))
        return
    if args.compositions:
        from ..generation.composition import composition_coverage

        rows = composition_coverage(project, seeds=SEEDS, exhaustive=args.exhaustive)
        totals = summary(rows)
        errors = []
        if args.exhaustive:
            from ..generation.composition_audit import audit_failures, audit_summary

            totals["verification"] = audit_summary(rows)
            errors.extend(audit_failures(rows))
        if args.require_diversity:
            path = project.root / "generation" / "diversity.json"
            if not path.is_file():
                parser.error(f"No reviewed diversity baseline at {path}")
            errors.extend(diversity_regressions(rows, json.loads(path.read_text())))
        if errors:
            import sys

            for error in errors:
                print(error, file=sys.stderr)
        print(json.dumps(rows if args.json else totals, indent=2))
        if errors or not totals["trials"] or totals["answered"] != totals["trials"]:
            raise SystemExit(1)
        return
    if args.scenarios:
        rows = list(inspect_scenarios(project))
        counts = Counter(row["status"] for row in rows)
        print(json.dumps(rows if args.json else counts, indent=2))
        if counts["clean"] != len(rows) or not rows:
            raise SystemExit(1)
        return
    rows = list(audit(project, args.pack))
    if args.json:
        print(json.dumps(rows, indent=2))
    else:
        for kind in ("premise", "ask"):
            print(kind, dict(Counter(row["status"] for row in rows if row["kind"] == kind)))


if __name__ == "__main__":
    main()
