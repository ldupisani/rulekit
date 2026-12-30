"""Local, revision-bound feedback and regression gates."""
from __future__ import annotations

import argparse
from datetime import date
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from . import ci, dev
from .impact import export_base, history, recommend, resolve_base
from .runner import ROOT, RUNS, Run, Superseded, inputs, revision, write_json

PYTHON = sys.executable
GO = [PYTHON, "-m", "rulekit.validation.gates"]
CLI = [PYTHON, "-m", "rulekit.cli", "--project", "projects/curated"]


def latest_results():
    for path in sorted(RUNS.glob("*/timings/summary.json"), reverse=True):
        status = path.parent.parent / "status.json"
        if not status.is_file():
            continue
        run = json.loads(status.read_text())
        if run["status"] in {"passed", "failed"} and run["mode"] in {"synthetic", "check", "full"}:
            if any(s["name"] == "curated" for s in run["steps"]):
                return path.parent
    return None


def tier(plan):
    files = plan["files"]
    if plan.get("unknown") or not files:
        return "broad"
    if all(f.startswith("tests/") for f in files):
        return "tests"
    if all(f.startswith(("tests/", "packs/arithmetic/rules/")) for f in files):
        if plan["changed"] and plan["changed"] == plan["generation_only"]:
            return "generation"
    return "broad"


def summarize(directory):
    rows = history(directory)
    missed = [name for name, row in rows.items() if row["failed"] and not row["selected"]]
    totals = {stage: round(sum(r.get(stage, 0) for r in rows.values()), 3)
              for stage in ("setup", "call", "teardown")}
    workers = {}
    for path in directory.glob("*.jsonl"):
        lines = path.read_text().splitlines()
        if lines:
            workers[path.stem] = dict(tests=len(lines), finished=json.loads(lines[-1])["finished"])
    write_json(directory / "summary.json", dict(tests=len(rows), worker_seconds=totals, workers=workers,
               predicted=sum(row["selected"] for row in rows.values()), missed_failures=missed,
               slowest=sorted(rows, key=lambda k: rows[k]["finished"] - rows[k]["started"],
                              reverse=True)[:30]))


def run_tests(run, plan, paths=()):
    timings = run.directory / "timings"
    timings.mkdir()
    write_json(timings / "plan.json", plan)
    command = [PYTHON, "-m", "pytest", "-q", "--tb=short", "--durations=40",
               "-p", "rulekit.validation.telemetry",
               *ci.skip_gate("focused" if paths else "local", run.directory / "skips.json")]
    if run.jobs > 1 and (not paths or len(paths) > 1):
        command.extend(["-n", str(run.jobs), "--dist=worksteal"])
    try:
        run.step("pytest", command + list(paths), env={"RULEKIT_TIMINGS": str(timings)})
    finally:
        summarize(timings)


def dev_gate(run):
    base = run.data["base"]
    training = ROOT / "projects/gsm8k/data/gsm8k_train.parquet"
    if not training.is_file():
        raise RuntimeError("Local GSM8K training parquet required for the DEV gate")
    with tempfile.TemporaryDirectory() as temp:
        prior = Path(temp)
        export_base(base, prior)
        for split in ("dev-train", "dev-holdout"):
            run.check()
            before = dev.snapshot(run, prior, training, split, base, baseline=True)
            run.check()
            after = dev.snapshot(run, ROOT, training, split, run.data["revision"], baseline=False)
            outcome = dev.compare(before, after)
            outcome["counts"] = after["counts"]
            outcome["approved"] = after["approved"]
            outcome["fingerprints"] = [s["snapshot"]["fingerprint"] for s in (before, after)]
            write_json(run.directory / (split + ".json"), outcome)
            print(split, outcome, flush=True)
            if not outcome["passed"]:
                raise RuntimeError(f"{split} failed the regression gate")


def execute(run, args):
    mode = args.mode
    with run.exclusive():
        if mode == "clean":
            from .clean import validate_clean
            validate_clean(run)
            return
        if mode == "quick" and args.paths:
            run_tests(run, dict(selected=[p.split("::")[0].split("/")[-1] for p in args.paths],
                                seconds={}), args.paths)
            return
        if mode == "extended":
            run.step("prime", GO + ["--parity"])
            run.step("warm", GO + ["--parity"])
            run.step("uncached", GO + ["--parity"], env={"RULEKIT_TEST_CACHE": "0"})
            if len({(run.directory / f"{stage}.log").read_bytes()
                    for stage in ("prime", "warm", "uncached")}) != 1:
                raise RuntimeError("Cache parity failed")
            run_tests(run, dict(selected=[], seconds={}), [
                "tests/test_generation_optional_branches.py",
                "tests/test_generation_unbound_optional_slots.py",
            ])
            run.step("rotation", GO + ["--rotation", args.rotation])
            run.step("diversity", [PYTHON, "-m", "rulekit.validation.generation_coverage",
                                   "--project", "projects/curated", "--compositions", "--require-diversity", "--exhaustive"])
            return

        # Check Python even when the impact plan selects only changed tests.
        if mode in {"check", "synthetic", "full"}:
            run.step("lint-python", [PYTHON, *ci.checks()["lint-python"]])
        plan = recommend(run.data["base"], latest_results())
        risk = tier(plan)
        plan["tier"] = risk
        write_json(run.directory / "plan.json", plan)
        print(f"{risk} · {len(plan['changed'])} changed rules · "
              f"{len(plan['selected'])} priority targets", flush=True)
        if mode == "plan":
            return
        if mode == "quick":
            paths = sorted("tests/" + name for name in plan["selected"]
                                         if name.endswith(".py") and "/" not in name)
            if not paths:
                paths = ["tests/test_scoped_premise_reviews.py"]
            run_tests(run, plan, paths)
            return

        # Observation only. Never restrict the synthetic gate to predicted hits.
        if mode == "check" and risk == "tests":
            paths = {f for f in plan["files"] if f.startswith("tests/test_")
                     and f.endswith(".py") and (ROOT/f).exists()}
            if len(paths) == len(plan["files"]):
                paths.add("tests/test_no_corpus_strings_in_tests.py")
                run_tests(run, plan, sorted(paths))
                return
        run.step("lint", CLI + ["lint", "--fail-on-warning"])
        run.step("curated", CLI + ["bench", "--slice", "suite", "--twice"],
                 env={"RULEKIT_TEST_CACHE": "0"})
        if plan["changed"]:
            run.step("changed-rules", GO + ["--plan", str(run.directory / "plan.json")])
        run_tests(run, plan)
        if mode == "full" or (mode == "check" and risk == "broad"):
            dev_gate(run)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("plan", "quick", "check", "full", "synthetic", "extended", "clean", "status"))
    parser.add_argument("paths", nargs="*", help="Explicit pytest paths for quick feedback")
    parser.add_argument("--base", default="HEAD")
    parser.add_argument("--jobs", type=int, default=min(4, os.cpu_count() or 1))
    parser.add_argument("--rotation", default=date.today().isoformat())
    parser.add_argument("--background", action="store_true")
    parser.add_argument("--expected", help=argparse.SUPPRESS)
    args = parser.parse_args()
    os.chdir(ROOT)
    if args.mode == "status":
        current = revision(inputs())
        for status in sorted(RUNS.glob("*/status.json"), reverse=True)[:10]:
            row = json.loads(status.read_text())
            print(status.parent.name, row["mode"], row["status"],
                  "current" if row["revision"] == current else "stale", row["base"][:10])
        return 0
    if args.paths and (args.mode != "quick" or any(p.startswith("-") for p in args.paths)):
        parser.error("Test paths are only for quick feedback")
    if args.jobs < 1 or args.jobs > (os.cpu_count() or 1):
        parser.error("Choose a worker count between one and the local CPU count")
    os.environ.setdefault("RULEKIT_CACHE_DIR", str(ROOT / ".rulekit-cache" / "validation"))
    base = resolve_base(args.base)
    if args.background:
        RUNS.mkdir(parents=True, exist_ok=True)
        import uuid
        log = RUNS / (uuid.uuid4().hex + ".log")
        cmd = [PYTHON, "-m", "rulekit.validation", args.mode, *args.paths, "--jobs", str(args.jobs),
               "--rotation", args.rotation, "--base", base, "--expected", revision(inputs())]
        with log.open("w") as stream:
            subprocess.Popen(cmd, start_new_session=True, stdin=subprocess.DEVNULL,
                             stdout=stream, stderr=subprocess.STDOUT)
        print(f"Queued {args.mode} → {log}")
        return 0
    run = Run(args.mode, base, args.jobs)
    print(run.directory, flush=True)
    if args.expected and run.data["revision"] != args.expected:
        run.update("superseded")
        return 2
    try:
        execute(run, args)
    except Superseded as exc:
        print(exc, file=sys.stderr)
        return 2
    print(f"{args.mode} passed · {run.data['revision'][:12]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
