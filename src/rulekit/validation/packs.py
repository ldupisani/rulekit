"""Validate the same project manifests and lint targets in one read-only session."""
from pathlib import Path

from ..cli import lint_project
from ..data.project import ValidationSession

COMPILE = ("curated", "gsm8k", "difg", "asdiv", "svamp", "mawps", "scibench",
           "folio", "scratch", "cogs", "pmb")
LINT = ("curated", "gsm8k", "difg", "scratch", "cogs", "pmb")


def main():
    session = ValidationSession()
    projects = {}
    for name in COMPILE:
        projects[name] = session.project(Path("projects") / name)
        print(f"{name} compiled", flush=True)
    errors = 0
    for name in LINT:
        print(f"Linting {name}", flush=True)
        errors += lint_project(projects[name])
    return int(errors > 0)


if __name__ == "__main__":
    raise SystemExit(main())
