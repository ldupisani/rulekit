"""The data-free CI matrix. Listing it requires only the standard library."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

LINT = ("curated", "gsm8k", "difg", "scratch", "cogs", "pmb")


def skip_gate(policy, report):
    return ["-p", "rulekit.validation.skips", "--corpus-policy", policy,
            "--skip-report", str(report), "-rfEs"]


def checks(workers="auto"):
    """Commands after the Python executable, shared with the clean checkout gate."""
    return {
        "lint-python": ["-m", "ruff", "check", "."],
        "compile": ["-m", "rulekit.validation.packs", "--compile-only"],
        **{f"lint-{name}": ["-m", "rulekit.cli", "--project", f"projects/{name}", "lint", "--fail-on-warning"]
           for name in LINT},
        "synthetic": ["-m", "pytest", "-n", str(workers), "--dist=worksteal", "-q",
                      *skip_gate("isolated", os.environ.get("RULEKIT_SKIP_REPORT", ".rulekit-cache/skips.json"))],
        "determinism": ["-m", "rulekit.cli", "--project", "projects/curated",
                        "bench", "--slice", "suite", "--twice"],
    }


def require_data_free(root: Path):
    """Reject local inputs before pytest can open any corpus."""
    projects = root / "projects"
    for project in projects.iterdir():
        if project.is_symlink() or any(
            path.exists() or path.is_symlink()
            for path in (project / "data", project / "snapshots")
        ):
            raise ValueError(f"Expected a data-free checkout under {project}")
    if any(projects.rglob("*.parquet")):
        raise ValueError("Unexpected Parquet file in data-free projects")


def environment(target):
    if target == "determinism":
        return {"RULEKIT_TEST_CACHE": "0"}
    return {"RULEKIT_CACHE_DIR": os.path.abspath(".rulekit-cache/validation")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", choices=["list", *checks()])
    parser.add_argument("--jobs", type=int, default=None)
    args = parser.parse_args()
    target = args.target
    if target == "list":
        print(json.dumps(list(checks())))
        return 0
    if target == "synthetic":
        require_data_free(Path.cwd())
    return subprocess.run([sys.executable, *checks(args.jobs or "auto")[target]],
                          env={**os.environ, **environment(target)}).returncode


if __name__ == "__main__":
    raise SystemExit(main())
