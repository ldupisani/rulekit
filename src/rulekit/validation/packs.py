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
        # Group exact diagnostics for display only. Each registry is checked
        # independently and contributes its own blocking status.
        reports: dict[str, set[str]] = {}
        for name in LINT:
            if name not in projects:
                print(f"Cannot lint {name} because compilation failed", flush=True)
                failed = True
                continue
            print(f"Linting {name}", flush=True)
            try:
                def record(finding, project=name):
                    reports.setdefault(str(finding), set()).add(project)

                if lint_project(projects[name], fail_on_warning=True, report=record):
                    failed = True
            except Exception:
                traceback.print_exc()
                failed = True
        for message, owners in sorted(reports.items()):
            print(f"{message}  [projects: {', '.join(sorted(owners))}]")
        print(f"Distinct lint findings: {len(reports)}")
    return int(failed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compile-only", action="store_true")
    return validate(ValidationSession(), compile_only=parser.parse_args().compile_only)


if __name__ == "__main__":
    raise SystemExit(main())
