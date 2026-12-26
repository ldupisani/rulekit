"""Exercise the hosted checks against current source without any local corpora."""
from __future__ import annotations

import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from .ci import checks
from .runner import git


def export_sources(root, destination):
    """Include pending source edits, never local data, snapshots or linked trees."""
    for name in git("ls-files", "-co", "--exclude-standard", "-z", root=root).split(b"\0"):
        if not name:
            continue
        relative = Path(os.fsdecode(name))
        parts = relative.parts
        if (len(parts) >= 3 and parts[0] == "projects" and parts[2] in {"data", "snapshots"}
                or relative.suffix == ".parquet"):
            continue
        source = root / relative
        if source.is_symlink() or not source.resolve().is_relative_to(root.resolve()):
            raise ValueError(f"Linked source cannot be verified in isolation: {relative}")
        if not source.is_file():
            continue  # deleted in the working tree
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)


def validate_clean(run):
    with TemporaryDirectory(prefix="rulekit-ci-") as temp:
        root = Path(temp).resolve()
        export_sources(run.root, root)
        venv = root / ".venv"
        env = {
            "PYTHONPATH": "",
            "RULEKIT_SKIP_REPORT": str(run.directory / "skips.json"),
            "PYTHONNOUSERSITE": "1",
            "UV_PROJECT_ENVIRONMENT": str(venv),
            "VIRTUAL_ENV": str(venv),
            "RULEKIT_CACHE_DIR": str(root / ".rulekit-cache/validation"),
            "PATH": os.pathsep.join([str(venv / "bin"), os.environ["PATH"]]),
        }
        run.step("sync", ["uv", "sync", "--locked", "--all-extras", "--dev"], cwd=root, env=env)
        failed = []
        for target in checks():
            try:
                run.step(target, [venv / "bin/python", "-m", "rulekit.validation.ci",
                                  target, "--jobs", str(run.jobs)], cwd=root, env=env)
            except RuntimeError as exc:
                print(exc, flush=True)
                failed.append(target)
        if failed:
            raise RuntimeError(f"Clean validation failed for {', '.join(failed)}")
