"""Measure fresh Designer processes with an isolated cache and compare exact evidence."""
from __future__ import annotations

import argparse
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter, sleep


def _run(project_root, reference):
    from ..data.project import load_project
    from ..execution import exhaustive
    from ..generation.ask_verification import control_counts
    from ..generation.review_coverage import review_evidence
    from ..server.review_refresh import ReviewRefresh

    exhaustive.set(reference)
    project = load_project(project_root)
    start = perf_counter()
    if reference:
        controls = Counter()
        token = control_counts.set(controls)
        try:
            report = review_evidence(project)
        finally:
            control_counts.reset(token)
        metrics = {"total_s": perf_counter() - start, "controls": dict(controls)}
    else:
        refresh = ReviewRefresh()
        token = ""
        while True:
            data = json.loads(refresh.panel(project, None, view="validated",
                                            limit=1, offset=0, since=token).body)
            if data.get("error"):
                raise RuntimeError(data["error"])
            if data["ready"]:
                report, metrics = data["coverage"], data["metrics"]
                break
            token = data["token"]
            sleep(0.05)
    # Compare all examples, statuses and diagnostics, never just aggregate counts.
    digest = sha256(json.dumps(report, sort_keys=True, allow_nan=False).encode()).hexdigest()
    return {"registry": project.registry.fingerprint, "coverage_sha256": digest, **metrics}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, default=Path("projects/curated"))
    parser.add_argument("--verify", action="store_true", help="Also compare independent exhaustive replay")
    parser.add_argument("--phase", choices=("cold", "warm", "reference"), help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.phase:
        print(json.dumps(_run(args.project, args.phase == "reference")))
        return
    with TemporaryDirectory(prefix="rulekit-reviews-") as root:
        baseline = None
        for phase in (["cold", "warm", "reference"] if args.verify else ["cold", "warm"]):
            output = subprocess.check_output(
                [sys.executable, "-m", "rulekit.validation.review_benchmark",
                 "--project", str(args.project), "--phase", phase], text=True,
                env={**os.environ, "RULEKIT_CACHE_DIR": root,
                     "RULEKIT_TEST_CACHE": "0" if phase == "reference" else "1"},
            )
            row = json.loads(output)
            print(json.dumps({"phase": phase, **row}, sort_keys=True), flush=True)
            if phase == "cold":
                baseline = row
            elif any(row[k] != baseline[k] for k in ("registry", "coverage_sha256")):
                raise SystemExit(f"{phase} registry or coverage differs from cold replay")
            # A skipped counterfactual can leave today's report unchanged.
            # Warm cache hits intentionally do not repeat those solves.
            if phase == "reference" and row["controls"] != baseline["controls"]:
                raise SystemExit("reference verification controls differ from cold replay")


if __name__ == "__main__":
    main()
