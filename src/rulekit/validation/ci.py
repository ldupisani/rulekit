"""The data-free CI matrix. Listing it requires only the standard library."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

LINT = ("curated", "gsm8k", "difg", "scratch", "cogs", "pmb")


def checks(workers="auto"):
    """Commands after the Python executable, shared with the clean checkout gate."""
    return {
        "compile": ["-m", "rulekit.validation.packs", "--compile-only"],
        **{f"lint-{name}": ["-m", "rulekit.cli", "--project", f"projects/{name}", "lint", "--fail-on-warning"]
           for name in LINT},
        "synthetic": ["-m", "pytest", "-n", str(workers), "--dist=worksteal", "-q"],
        "determinism": ["-m", "rulekit.cli", "--project", "projects/curated",
                        "bench", "--slice", "suite", "--twice"],
    }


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
    return subprocess.run([sys.executable, *checks(args.jobs or "auto")[target]],
                          env={**os.environ, **environment(target)}).returncode


if __name__ == "__main__":
    raise SystemExit(main())
