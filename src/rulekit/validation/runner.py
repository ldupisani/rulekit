"""Local validation coordination. Results belong to a particular set of inputs."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
from functools import lru_cache
import hashlib
from importlib.metadata import distributions
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[3]
RUNS = ROOT / ".rulekit-cache" / "runs"
ENVIRONMENT = (sys.version, sys.platform, sys.executable, sorted(
    (dist.name, dist.version) for dist in distributions() if dist.name
))


def git(*args, root=ROOT):
    return subprocess.check_output(["git", *args], cwd=root)


@lru_cache(maxsize=8192)
def _digest(path, identity):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inputs(root=ROOT):
    """Include staged, unstaged and untracked inputs. Deletions remove the path."""
    files = {}
    for name in git("ls-files", "-co", "--exclude-standard", "-z", root=root).split(b"\0"):
        if not name:
            continue
        relative = os.fsdecode(name)
        path = root / relative
        try:
            stat = path.stat()
            if path.is_file():
                files[relative] = _digest(path, (stat.st_ino, stat.st_ctime_ns, stat.st_mtime_ns, stat.st_size))
        except FileNotFoundError:
            continue
    # Dataset contents are never copied into a run. DEV additionally checks
    # the actual input digest before using a baseline.
    for path in sorted(root.glob("projects/*/data/*.parquet")):
        stat = path.stat()
        files[str(path.relative_to(root))] = [stat.st_size, stat.st_mtime_ns, stat.st_ino]
    return files


def revision(files):
    return hashlib.sha256(json.dumps([ENVIRONMENT, files], sort_keys=True).encode()).hexdigest()


def write_json(path, data):
    tmp = path.with_suffix(f".{uuid4().hex}.tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True))
    os.replace(tmp, path)


class Superseded(Exception):
    pass


class Run:
    def __init__(self, mode, base, jobs, root=ROOT):
        self.root = root
        self.jobs = jobs
        self.directory = root / ".rulekit-cache" / "runs" / (
            datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S") + "-" + uuid4().hex[:8]
        )
        self.directory.mkdir(parents=True)
        manifest = inputs(root)
        write_json(self.directory / "inputs.json", manifest)
        self.data = dict(mode=mode, base=base, revision=revision(manifest), jobs=jobs, steps=[])
        self.update("queued")

    def update(self, status):
        self.data["status"] = status
        write_json(self.directory / "status.json", self.data)

    def check(self):
        if self.data["revision"] != revision(inputs(self.root)):
            raise Superseded("Working inputs changed. This run cannot certify the new revision.")

    @contextmanager
    def exclusive(self):
        # One budget for all foreground and background validation runs.
        with (self.directory.parent / "workers.lock").open("a") as lock:
            try:
                while True:
                    self.check()
                    try:
                        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        time.sleep(2)
                self.update("running")
                yield
                self.check()
            except Superseded:
                self.update("superseded")
                raise
            except BaseException:
                self.update("failed")
                raise
            else:
                self.update("passed")

    def step(self, name, command, *, env=None, cwd=None):
        self.check()
        log = self.directory / (name + ".log")
        print(f"{name} → {log}", flush=True)
        entry = dict(name=name, log=log.name, command=list(map(str, command)))
        self.data["steps"].append(entry)
        self.update("running")
        started = time.monotonic()
        with log.open("w") as stream:
            process = subprocess.Popen(command, cwd=cwd or self.root, start_new_session=True,
                                       stdout=stream, stderr=subprocess.STDOUT,
                                       env={**os.environ, **(env or {})})
            try:
                while True:
                    try:
                        result = process.wait(timeout=3)
                        break
                    except subprocess.TimeoutExpired:
                        self.check()
            finally:
                if process.poll() is None:
                    os.killpg(process.pid, signal.SIGTERM)
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        os.killpg(process.pid, signal.SIGKILL)
                        process.wait()
                entry.update(seconds=round(time.monotonic() - started, 3), exit=process.returncode)
                self.update("running")
        self.check()
        if result:
            raise RuntimeError(f"{name} failed, see {log}")
