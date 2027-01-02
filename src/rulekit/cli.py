"""rulekit CLI: parse | solve | diagnose | bench | diff."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from .data.project import load_project, load_project_doc
from .data.schemas import InferenceScope, PurchaseScope
from .harness.bench import run_suite, write_snapshot
from .harness.snapshot import diff as snapshot_diff, load_snapshot
from .kernel.engine import diagnose as run_diagnose, solve


def _registry(args):
    project = load_project(args.project)
    return project, project.registry


def cmd_solve(args) -> int:
    _project, reg = _registry(args)
    result = solve(args.text, reg, reference_year=args.reference_year,
                   interpretation=getattr(args, "interpretation", None))
    if args.json:
        print(json.dumps(run_diagnose(result), indent=2))
    else:
        a = result.answer
        print(f"{a.kind}: {a.value if a.value is not None else '(no result)'}")
        print(f"  reason: {a.reason}")
        if a.clarification and not a.clarification.selected:
            print(a.clarification.prompt)
            for option in a.clarification.options:
                print(f"  {option.label} · {option.description} · {option.id}")
        for assumption in a.assumptions:
            print(f"  assumption: {assumption.description}")
            scope = assumption.scope
            if isinstance(scope, PurchaseScope):
                print(f"  {scope.actor} · {scope.item} · {scope.basis} · "
                      f"{scope.opening:g} → {scope.closing:g} {scope.currency}")
            elif isinstance(scope, InferenceScope):
                sources = ", ".join(str(i + 1) for i in assumption.sentences)
                print(f"  {assumption.origin} · {scope.activity} · sources {sources}")
            elif scope:
                print(f"  {scope.actor} · {scope.item} · {scope.items_per_period} per {scope.period} · "
                      f"duration {scope.duration:g} × {scope.duration_unit}")
                print(f"  {scope.basis} · {scope.selected_periods} of {scope.activity_periods} periods · "
                      f"target {scope.target}")
        if args.trace:
            if a.proof:
                for step in a.proof.steps:
                    print(f"  [{step.rule}] {step.detail}")
            for event in result.trace():
                if event["kind"] == "question-assumption":
                    print(f"  [{event['sentence']}] question-assumption {event['text']}")
                    continue
                if event["kind"] == "question-evidence":
                    print(f"  [{event['sentence']}] {event['ask']} {event['core']}")
                    for clause in event["clauses"]:
                        print(f"    {clause['role']} ({clause['status']}) {clause['reader']} "
                              f"{clause['span']} {clause['text']}")
                    continue
                if event["kind"] == "agreement-ambiguity":
                    retained = event["retained"]
                    deduped = event["deduped"]
                    print(
                        "  [fact] agreement-ambiguity "
                        f"{retained['source']}@{retained['sentence']} == "
                        f"{deduped['source']}@{deduped['sentence']}"
                    )
                    continue
                print(
                    f"  [{event['sentence']}:{event['seq']:03d}] {event['kind']:<20} "
                    f"u{event['target']}  {event['reason']}"
                )
    return 0


def cmd_diagnose(args) -> int:
    _project, reg = _registry(args)
    result = solve(args.text, reg, reference_year=args.reference_year,
                   interpretation=getattr(args, "interpretation", None))
    print(json.dumps(run_diagnose(result), indent=2))
    return 0


def cmd_bench(args) -> int:
    from .harness.firewall import INSPECTABLE_SLICES, record_test_look

    project, reg = _registry(args)
    if project.doc.projection is not None:
        from .harness.projection import (
            run_projection_suite,
            write_projection_snapshot,
        )

        projection = project.doc.projection
        if not args.slice:
            print(
                "projection project: --slice "
                f"{'|'.join(sorted(projection.splits))} required",
                file=sys.stderr,
            )
            return 2
        split = projection.splits.get(args.slice)
        if split is None:
            print(
                f"unknown projection slice {args.slice!r}; choose one of "
                f"{', '.join(sorted(projection.splits))}",
                file=sys.stderr,
            )
            return 2
        inspectable = project.projection_slice_inspectable(args.slice)
        if not inspectable and not args.spend_test_look:
            print(
                f"{args.slice.upper()} is one-look and aggregate-only: add "
                "--spend-test-look to spend it (recorded in the ledger)",
                file=sys.stderr,
            )
            return 2
        if not inspectable and args.limit is not None:
            print(
                "refusing --limit on an aggregate-only projection slice: "
                "a partial protected look is not a valid look",
                file=sys.stderr,
            )
            return 2
        items = project.projection_items(args.slice, spend_test_look=args.spend_test_look)
        if args.limit:
            print(
                f"⚠ PARTIAL FIREWALL: --limit {args.limit} — a prefix number is "
                "not the slice number; never ship on it"
            )
            items = items[: args.limit]
        report = run_projection_suite(
            items,
            reg,
            jobs=args.jobs,
            project_dir=args.project,
        )
        print(report.summary(items_visible=inspectable))
        if not inspectable:
            ledger = project.snapshots_dir / f"{args.slice}-ledger.jsonl"
            record_test_look(ledger, report.fingerprint, report.aggregates())
            print(f"{args.slice} look SPENT -> {ledger.relative_to(project.root)}")
            return 0
        if args.snapshot:
            path = project.snapshots_dir / args.snapshot
            write_projection_snapshot(report, path)
            print(f"snapshot -> {path}")
        if args.emit_snapshot:
            Path(args.emit_snapshot).write_text(
                json.dumps(report.to_snapshot(), sort_keys=True)
            )
        if args.twice:
            if args.jobs > 1:
                second = run_projection_suite(items, reg, jobs=1)
                if report.to_snapshot() != second.to_snapshot():
                    print(
                        f"DETERMINISM FAILURE: --jobs {args.jobs} "
                        "disagrees with serial",
                        file=sys.stderr,
                    )
                    return 3
                print(
                    f"determinism: --jobs {args.jobs} matches serial "
                    "(same process)"
                )
            fresh = _rerun_in_subprocess(args)
            if fresh is None:
                print(
                    "DETERMINISM FAILURE: the fresh-process re-run did not complete",
                    file=sys.stderr,
                )
                return 3
            if fresh != report.to_snapshot():
                print(
                    "DETERMINISM FAILURE: a fresh process disagrees with this one",
                    file=sys.stderr,
                )
                return 3
            print("determinism: a fresh process produces an identical snapshot")
        return 1 if report.counts["incorrect"] else 0

    if args.slice == "suite" or (not args.slice and not project.doc.datasets):
        items = project.suite_items()
        if not items:
            print("project has no suite", file=sys.stderr)
            return 2
    elif project.doc.datasets:
        if not args.slice:
            print(
                "dataset project: --slice suite|dev|dev-train|dev-holdout|test required",
                file=sys.stderr,
            )
            return 2
        if args.slice == "test" and not args.spend_test_look:
            print(
                "TEST is one-look and aggregate-only: add --spend-test-look to "
                "spend it (recorded in the ledger)",
                file=sys.stderr,
            )
            return 2
        if args.slice == "test" and args.limit is not None:
            print("refusing --limit on aggregate-only TEST", file=sys.stderr)
            return 2
        items = project.dataset_items(args.slice, spend_test_look=args.spend_test_look)
    else:
        items = project.suite_items()
        if not items:
            print("project has no suite or datasets", file=sys.stderr)
            return 2
    if args.limit:
        print(f"⚠ PARTIAL FIREWALL: --limit {args.limit} — a prefix number is "
              "not the slice number; never ship on it")
        items = items[: args.limit]

    report = run_suite(items, reg, jobs=args.jobs, project_dir=args.project)
    report = report.with_dev_review(project.doc, args.slice)
    inspectable = (
        not project.doc.datasets
        or args.slice in INSPECTABLE_SLICES
        or args.slice == "suite"
    )
    print(report.summary(items_visible=inspectable))
    if project.doc.datasets and args.slice == "test":
        record_test_look(
            project.snapshots_dir / "test-ledger.jsonl", reg.fingerprint, report.aggregates()
        )
        print("test look SPENT -> snapshots/test-ledger.jsonl")
        return 0
    if args.snapshot:
        if not inspectable:
            print("refusing to snapshot an aggregate-only slice", file=sys.stderr)
            return 2
        path = project.snapshots_dir / args.snapshot
        write_snapshot(report, path)
        print(f"snapshot -> {path}")
    if args.emit_snapshot:
        Path(args.emit_snapshot).write_text(json.dumps(report.to_snapshot(), sort_keys=True))
    if args.twice and not inspectable:
        # a determinism check must never be a reason to touch TEST
        print("refusing --twice on an aggregate-only slice", file=sys.stderr)
        return 2
    if args.twice:
        # TWO INDEPENDENT CHECKS, because one process cannot make the other's
        # claim.
        #
        # (a) IN-PROCESS, and only when it says something. With `--jobs > 1` the
        #     re-run is deliberately SERIAL, making it a parallel-vs-serial
        #     equivalence proof. At `--jobs 1` — the DEFAULT — it would be the
        #     same code re-running under the same conditions in the same
        #     interpreter, which agrees with itself by construction, so it is
        #     skipped rather than printed as reassurance.
        if args.jobs > 1:
            second = run_suite(items, reg, jobs=1)
            if report.to_snapshot() != second.to_snapshot():
                print(
                    f"DETERMINISM FAILURE: --jobs {args.jobs} disagrees with serial",
                    file=sys.stderr,
                )
                return 3
            print(f"determinism: --jobs {args.jobs} matches serial (same process)")

        # (b) FRESH PROCESS. This is the check the flag always claimed to be
        #     making and never was: a second in-process run shares every module
        #     global, every cache and every import-order effect with the first,
        #     so it CANNOT see the failures that matter — state that leaks
        #     across runs, or a result that depends on anything established at
        #     import. `docs/architecture.md`'s determinism invariant is about
        #     fresh processes, so the re-run has to be one.
        fresh = _rerun_in_subprocess(args)
        if fresh is None:
            print("DETERMINISM FAILURE: the fresh-process re-run did not complete",
                  file=sys.stderr)
            return 3
        if fresh != report.to_snapshot():
            print("DETERMINISM FAILURE: a fresh process disagrees with this one",
                  file=sys.stderr)
            return 3
        print("determinism: a fresh process produces an identical snapshot")
    return 0 if report.counts["wrong"] == 0 else 1


def _rerun_in_subprocess(args) -> dict | None:
    """Re-run this bench in a FRESH interpreter and return its snapshot.

    Spawned with `-I` (isolated: no user site-packages, no inherited PYTHONPATH)
    so the second process is not merely a fork of this one's environment. The
    child writes a canonical snapshot to a temp file rather than to stdout,
    because stdout carries progress output that would have to be parsed — and a
    determinism check that depends on parsing is a determinism check with its
    own failure mode.

    Returns None if the child fails for any reason; the caller treats that as a
    FAILURE rather than a pass, because "could not verify" is not "verified".
    """
    import json
    import subprocess
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "snapshot.json"
        cmd = [
            sys.executable, "-I", "-m", "rulekit.cli",
            "--project", str(args.project),
            "bench", "--slice", args.slice or "dev-train",
            "--jobs", "1",
            "--emit-snapshot", str(out),
        ]
        env = dict(os.environ)
        env["PYTHONHASHSEED"] = "0"
        try:
            proc = subprocess.run(cmd, capture_output=True, env=env, timeout=1800)
        except (OSError, subprocess.TimeoutExpired):
            return None
        if proc.returncode not in (0, 1) or not out.exists():
            # 1 is "wrong answers present", which is orthogonal to determinism
            sys.stderr.write(proc.stderr.decode(errors="replace")[-2000:])
            return None
        return json.loads(out.read_text())


def cmd_stats(args) -> int:
    from collections import Counter

    from .harness.firewall import INSPECTABLE_SLICES

    project, reg = _registry(args)
    slice_name = args.slice or "dev-train"
    if project.doc.projection is not None:
        from .harness.projection import run_projection_suite

        if not project.projection_slice_inspectable(slice_name):
            print(
                "stats runs on inspectable projection slices only (the firewall)",
                file=sys.stderr,
            )
            return 2
        items = project.projection_items(slice_name)
        report = run_projection_suite(items, reg)
        unknown = Counter(
            word
            for result in report.results
            for word in result.unknown_words
        )
        print(report.summary())
        print("\nmost frequent unknown words (the vocabulary worklist):")
        for word, count in unknown.most_common(args.top):
            print(f"  {count:5d}  {word}")
        return 0
    if project.doc.datasets:
        if slice_name not in INSPECTABLE_SLICES:
            print("stats runs on inspectable slices only (the firewall)", file=sys.stderr)
            return 2
        items = project.dataset_items(slice_name)
    else:
        items = project.suite_items()
        slice_name = "suite"
    report = run_suite(items, reg).with_dev_review(project.doc, slice_name)

    unknown = Counter()
    reasons = Counter()
    rules = Counter()
    for r in report.results:
        for w in r.unknown_words:
            unknown[w] += 1
        if r.outcome in ("declined", "errored"):
            reasons[r.reason.split("(")[0].split(" for ")[0].strip()[:60]] += 1
        if r.outcome == "correct":
            for rule in r.rules or ["fold-only"]:
                rules[rule] += 1
    print(report.summary())
    print("\nmost frequent unknown words (the vocabulary worklist):")
    for w, n in unknown.most_common(args.top):
        print(f"  {n:5d}  {w}")
    print("\ndecline reasons (the structure worklist):")
    for reason, n in reasons.most_common(args.top):
        print(f"  {n:5d}  {reason}")
    print("\nrule attribution (where correct answers come from):")
    for rule, n in rules.most_common():
        print(f"  {n:5d}  {rule}")
    return 0


def cmd_lint(args) -> int:
    project = _registry(args)[0]
    if getattr(args, "grammar_roles", False):
        import json
        from .validation.grammatical_roles import audit_roles
        print(json.dumps(list(audit_roles(project.registry, project.source_index)), ensure_ascii=False))
        return 0
    if getattr(args, "notation", False):
        import json
        grammar = project.registry.notation
        print(json.dumps(list(grammar.audit()) if grammar else [], ensure_ascii=False))
        return 0
    if getattr(args, "similarity", False):
        from .authoring.similarity import (
            find_consolidation_targets,
            find_rule_clusters,
            find_rule_motifs,
        )

        prem_cl = find_rule_clusters(project, kind="premise", min_similarity=0.80, limit=10)
        ask_cl = find_rule_clusters(project, kind="ask", min_similarity=0.80, limit=10)
        motifs = find_rule_motifs(project, min_rules=5, limit=10)
        cons = find_consolidation_targets(project, min_similarity=0.75, limit=10)
        print(
            f"similarity summary (informational): "
            f"premise_clusters={prem_cl['total_clusters']} ({prem_cl['total_pairs_matched']} pairs), "
            f"ask_clusters={ask_cl['total_clusters']} ({ask_cl['total_pairs_matched']} pairs), "
            f"literal_drift={len(motifs['literal_drift'])}, "
            f"single_rule_batch_kinds={cons['single_rule_batch_kinds']}/{cons['total_batch_kinds']} "
            f"(consolidation_targets={cons['total_targets']})"
        )
        for label, cl_list in (("top premise clusters", prem_cl["clusters"]), ("top ask clusters", ask_cl["clusters"])):
            print(f"\n{label}:")
            for c in cl_list[:10]:
                ids = ", ".join(m["id"] for m in c["members"][:4])
                more = f" (+{c['size'] - 4})" if c["size"] > 4 else ""
                print(
                    f"  [{c['bucket']:17s} sim={c['avg_similarity']:.2f} n={c['size']:2d}] "
                    f"{ids}{more} — {c['top_hint']}"
                )
        if motifs["literal_drift"]:
            print("\ntop literal-vs-category drift:")
            for d in motifs["literal_drift"][:10]:
                print(f"  lit:'{d['word']}' in {d['rule_count']} rules -> categories {d['existing_categories'][:4]}")
        return 0
    return lint_project(project, category=args.category, verbose=args.verbose,
                        fail_on_warning=args.fail_on_warning)


def lint_project(_project, *, category=None, verbose=False, fail_on_warning=False,
                 report=print) -> int:
    from .lint.blast_radius import blast_radius
    from .lint.checks import lint_checks
    from .lint.overlap import lint_overlaps
    from .lint.templates import lint_templates

    reg = _project.registry
    if category:
        if category not in reg.category_parents:
            print(f"unknown category {category!r}", file=sys.stderr)
            return 2
        print(blast_radius(reg, category).summary())
        return 0
    findings = lint_overlaps(reg) + lint_checks(reg) + lint_templates(_project.packs)
    if (_project.root / "ask-coverage.yaml").is_file():
        from ruamel.yaml.error import YAMLError
        from .generation.ask_coverage import AskCoverage
        from .lint.overlap import Finding

        try:
            AskCoverage.read(_project.root).validate_inventory(_project)
        except (ValueError, YAMLError) as exc:
            findings.append(Finding("error", "ask-coverage", str(exc)))
    for finding in findings:
        if verbose or finding.level != "info":
            report(finding)
    errors = sum(f.level == "error" for f in findings)
    warnings = sum(f.level == "warning" for f in findings)
    print(f"lint: {errors} errors, {warnings} warnings, "
          f"{sum(f.level == 'info' for f in findings)} info")
    return int(bool(errors or (fail_on_warning and warnings)))


def cmd_serve(args) -> int:
    from pathlib import Path

    from .server.app import serve

    print(f"rulekit designer → http://{args.host}:{args.port}")
    serve(Path(args.project).resolve(), host=args.host, port=args.port)
    return 0


def cmd_mcp(args) -> int:
    from pathlib import Path

    from .mcp.server import serve_stdio

    return serve_stdio(Path(args.project).resolve())


def cmd_diff(args) -> int:
    root = Path(args.project).resolve()
    load_project_doc(root)
    before = load_snapshot(root / "snapshots" / args.before)
    after = load_snapshot(root / "snapshots" / args.after)
    d = snapshot_diff(before, after)
    print(d.summary())
    return 0 if d.ship else 1


def cmd_check_draft(args) -> int:
    from .authoring.draft_check import check_draft_yaml

    if args.file == "-":
        yaml_text = sys.stdin.read()
        draft_filename = "templates/draft.yaml"
    else:
        draft_path = Path(args.file)
        if not draft_path.is_file():
            print(f"error: draft file not found: {draft_path}", file=sys.stderr)
            return 2
        yaml_text = draft_path.read_text(encoding="utf-8")
        draft_filename = draft_path.as_posix()

    project, _reg = _registry(args)
    result = check_draft_yaml(
        project,
        yaml_text,
        target_pack=args.pack,
        mode=args.mode,
        min_similarity=args.min_similarity,
        include_local_templates=not args.no_local_templates,
        limit=args.limit,
        draft_filename=draft_filename,
    )
    if args.json:
        print(json.dumps(result, indent=2))
        return 0 if result.get("ok") and not result.get("summary", {}).get("errors") else 1

    if not result.get("ok"):
        print(f"error: {result.get('error', 'draft check failed')}", file=sys.stderr)
        return 1

    fmt = result["detected_format"]
    wrapped = " (auto-wrapped fragment)" if result.get("wrapped_fragment") else ""
    print(f"Draft check [{fmt}{wrapped}] against pack {args.pack!r} ({result['elapsed_ms']} ms)")
    for chk in result.get("preflight", []):
        mark = "OK" if chk["ok"] else "WARN"
        print(f"  [{mark}] {chk['label']}")
    for item in result.get("items", []):
        print(f"\n- {item['id']} ({item['kind']}) -> {item['verdict_label']}")
        for iss in item.get("issues", []):
            print(f"    [{iss['level']}] {iss['code']}: {iss['message']}")
        if item.get("exact_template_match"):
            m = item["exact_template_match"]
            print(f"    EXACT TEMPLATE REUSE: {m['template_ref']} ({m['display_file']}:{m['line']})")
        if item.get("absorbed_standalone_rules"):
            abs_rows = item["absorbed_standalone_rules"]
            print(f"    ABSORBS {len(abs_rows)} STANDALONE RULE(S):")
            for r in abs_rows:
                print(f"      - {r['id']} ({r['file']}:{r['line']})")
        for t in item.get("similar_templates", [])[:3]:
            print(
                f"    TEMPLATE {round(t['similarity'] * 100):3d}% [{t['scope']}] "
                f"{t['name']} ({t['file']}:{t['line']})"
            )
        for r in item.get("similar_rules", [])[:3]:
            print(
                f"    RULE     {round(r['similarity'] * 100):3d}% [{r['bucket']}] "
                f"{r['id']} ({r['file']}:{r['line']})"
            )
        for r in item.get("near_miss_rules", [])[:3]:
            print(
                f"    NEAR-MISS {round(r['similarity'] * 100):3d}% "
                f"{r['id']} ({r['file']}:{r['line']})"
            )
    return 0 if not result.get("summary", {}).get("errors") else 1


def cmd_pack(args) -> int:
    from .authoring.overlay import check_overlay_promotion, scaffold_overlay_pack

    if args.pack_command == "init":
        requires = list(args.requires or [])
        if args.extends and not requires:
            ext_path = Path(args.extends)
            if (ext_path / "project.yaml").is_file():
                requires = list(load_project_doc(ext_path).packs)
            elif (Path("projects") / args.extends / "project.yaml").is_file():
                requires = list(load_project_doc(Path("projects") / args.extends).packs)
            else:
                requires = [args.extends]
        try:
            result = scaffold_overlay_pack(
                args.name,
                Path(args.dest),
                requires=requires or None,
                description=args.description,
                force=args.force,
            )
        except (ValueError, FileExistsError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        if args.json:
            print(json.dumps(result, indent=2))
        else:
            print(f"Created overlay pack '{result['name']}' at {result['pack_dir']}")
            for path in result["written_files"]:
                print(f"  + {path}")
            print("\n" + result["project_yaml_snippet"].rstrip())
        return 0

    if args.pack_command == "check-promote":
        project, _reg = _registry(args)
        try:
            report = check_overlay_promotion(Path(args.pack_dir), project)
        except Exception as exc:  # noqa: BLE001
            print(f"error: {exc}", file=sys.stderr)
            return 2
        if args.json:
            print(json.dumps(report, indent=2))
        else:
            s = report["summary"]
            status = "READY" if report["ready_for_promotion"] else "NEEDS WORK"
            print(
                f"Overlay '{report['pack_name']}' promotion check: {status} "
                f"({s['words']} words, {s['categories']} categories, "
                f"{s['premises']} premises, {s['asks']} asks)"
            )
            for finding in report["new_lint_findings"]:
                print(f"  [{finding['level']}] {finding['code']}: {finding['message']}")
            for issue in report["literal_issues"]:
                print(f"  [literal] {issue}")
            for gen in report["generation"]:
                if gen["ok"]:
                    print(f"  [gen ok] {gen['rule_id']}: {gen['specimen']}")
                else:
                    print(f"  [gen fail] {gen['rule_id']}: {gen['error']}")
        return 0 if report["ready_for_promotion"] else 1

    return 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="rulekit")
    parser.add_argument("--project", default=".", help="project directory")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("solve", help="parse + answer a text")
    p.add_argument("text")
    p.add_argument("--trace", action="store_true")
    p.add_argument("--json", action="store_true")
    p.add_argument(
        "--reference-year",
        type=int,
        help="absolute calendar year used to resolve deictic questions such as 'now'",
    )
    p.add_argument("--interpretation", help="question-local selection ID, or review-assumptions")
    p.set_defaults(fn=cmd_solve)

    p = sub.add_parser("diagnose", help="the epistemic report for a text")
    p.add_argument("text")
    p.add_argument(
        "--reference-year",
        type=int,
        help="absolute calendar year used to resolve deictic questions such as 'now'",
    )
    p.add_argument("--interpretation", help="question-local selection ID, or review-assumptions")
    p.set_defaults(fn=cmd_diagnose)

    p = sub.add_parser("bench", help="run the project suite or a dataset slice")
    p.add_argument(
        "--slice",
        help=(
            "suite|dev|dev-train|dev-holdout|calibration|test|generalization"
        ),
    )
    p.add_argument("--limit", type=int, help="prefix only — prints a PARTIAL FIREWALL warning")
    p.add_argument("--spend-test-look", action="store_true",
                   help="required for --slice test; the look is recorded in the ledger")
    p.add_argument("--snapshot", help="write snapshot JSON under snapshots/")
    p.add_argument("--twice", action="store_true", help="determinism self-check")
    p.add_argument(
        "--emit-snapshot", metavar="PATH",
        help="write the canonical snapshot to PATH (used by --twice's fresh-process re-run)",
    )
    p.add_argument("--jobs", type=int, default=1,
                   help="fan items out over N processes (default 1). Output is "
                        "byte-identical to a serial run. Choose this explicitly "
                        "to control CPU use alongside other development work.")
    p.set_defaults(fn=cmd_bench)

    p = sub.add_parser("stats", help="unknown-word worklist, decline taxonomy, rule attribution")
    p.add_argument("--slice", help="inspectable slice (default dev-train)")
    p.add_argument("--top", type=int, default=25)
    p.set_defaults(fn=cmd_stats)

    p = sub.add_parser("lint", help="static checks: overlaps, overrides, blast radius")
    p.add_argument("--category", help="print the blast-radius report for a category")
    p.add_argument("--verbose", action="store_true", help="include info findings")
    p.add_argument("--grammar-roles", action="store_true",
                   help="Audit pronouns, participant slots and determiners in ordinary and calculation readers")
    p.add_argument("--notation", action="store_true",
                   help="Output expanded notation components and their origins as JSON")
    p.add_argument("--similarity", action="store_true",
                   help="Print informational rule-similarity clusters, literal drift, and consolidation targets")
    p.add_argument("--fail-on-warning", action="store_true",
                   help="fail for warnings as well as errors, as in CI")
    p.set_defaults(fn=cmd_lint)

    p = sub.add_parser("diff", help="diff two snapshots (ship gate)")
    p.add_argument("before")
    p.add_argument("after")
    p.set_defaults(fn=cmd_diff)

    p = sub.add_parser("serve", help="the visual designer (local web UI)")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8321)
    p.set_defaults(fn=cmd_serve)

    p = sub.add_parser(
        "mcp",
        help="Model Context Protocol stdio server for rule exploration, generation, and review",
    )
    p.set_defaults(fn=cmd_mcp)

    p = sub.add_parser(
        "pack",
        help="scaffold and validate project-local overlay packs",
    )
    pack_sub = p.add_subparsers(dest="pack_command", required=True)

    p_init = pack_sub.add_parser("init", help="scaffold a new project-local overlay pack")
    p_init.add_argument("name", help="overlay pack name (lowercase letters, digits, hyphens)")
    p_init.add_argument(
        "--requires",
        nargs="+",
        help="base packs to require (default: core-english arithmetic)",
    )
    p_init.add_argument(
        "--extends",
        help="project name or directory whose pack list to extend (e.g. curated)",
    )
    p_init.add_argument("--dest", default="packs", help="destination parent directory (default: packs)")
    p_init.add_argument("--description", help="short pack description")
    p_init.add_argument("--force", action="store_true", help="overwrite an existing pack directory")
    p_init.add_argument("--json", action="store_true", help="output JSON")
    p_init.set_defaults(fn=cmd_pack)

    p_promote = pack_sub.add_parser(
        "check-promote",
        help="validate an overlay pack against the configured base project before upstreaming",
    )
    p_promote.add_argument("pack_dir", help="path to the overlay pack directory")
    p_promote.add_argument("--json", action="store_true", help="output JSON")
    p_promote.set_defaults(fn=cmd_pack)

    p_cd = sub.add_parser(
        "check-draft",
        help="validate a standalone or brand-new YAML draft against existing rules and templates in memory",
    )
    p_cd.add_argument("file", help="path to draft YAML file, or '-' to read from stdin")
    p_cd.add_argument("--pack", required=True, help="target pack name (e.g. arithmetic, logic)")
    p_cd.add_argument("--mode", choices=["auto", "rules", "templates"], default="auto")
    p_cd.add_argument("--min-similarity", type=float, default=0.65)
    p_cd.add_argument("--no-local-templates", action="store_true", help="check shared libraries only")
    p_cd.add_argument("--limit", type=int, default=8)
    p_cd.add_argument("--json", action="store_true", help="output JSON")
    p_cd.set_defaults(fn=cmd_check_draft)

    args = parser.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
