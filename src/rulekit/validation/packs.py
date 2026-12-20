"""Compile project manifests and lint in one read-only validation session."""
import argparse
from pathlib import Path
import traceback

from ..cli import lint_project
from ..data.project import ValidationSession
from .ci import LINT

COMPILE = ("curated", "gsm8k", "difg", "asdiv", "svamp", "mawps", "scibench",
           "folio", "scratch", "cogs", "pmb")


def validate(session, *, compile_only=False):
    projects = {}
    failed = False
    for name in COMPILE:
        try:
            projects[name] = session.project(Path("projects") / name)
        except Exception:
            # Collect independent manifest diagnostics, retaining a failing exit.
            print(f"{name} failed to compile", flush=True)
            traceback.print_exc()
            failed = True
        else:
            print(f"{name} compiled", flush=True)
    if not compile_only:
        for name in LINT:
            if name not in projects:
                print(f"Cannot lint {name} because compilation failed", flush=True)
                failed = True
                continue
            print(f"Linting {name}", flush=True)
            try:
                if lint_project(projects[name]):
                    failed = True
            except Exception:
                traceback.print_exc()
                failed = True
    return int(failed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compile-only", action="store_true")
    return validate(ValidationSession(), compile_only=parser.parse_args().compile_only)


if __name__ == "__main__":
    raise SystemExit(main())
