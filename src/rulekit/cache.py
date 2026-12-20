"""Opt-in, content-addressed validation caches. No executable object deserialization."""
from __future__ import annotations

from collections import Counter
from functools import lru_cache
from hashlib import sha256
from importlib.metadata import version
import json
import os
from pathlib import Path
import sys
import tempfile
import zlib

COUNTS = Counter()


def enabled() -> bool:
    return bool(os.getenv("RULEKIT_CACHE_DIR")) and os.getenv("RULEKIT_TEST_CACHE") != "0"


@lru_cache(maxsize=2)
def _revision(document):
    # One interpreter executes one revision. A new run starts fresh processes.
    root = Path(__file__).parent
    digest = sha256(repr((sys.version, version("pydantic"), version("ruamel.yaml"))).encode())
    for path in sorted(root.rglob("*.py")):
        relative = path.relative_to(root)
        if relative.parts[0] in {"validation", "cli.py"}:
            continue
        if document and relative.parts[0] not in {"data", "cache.py", "numeric.py"}:
            continue
        digest.update(str(path.relative_to(root)).encode())
        digest.update(sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def _path(kind, key):
    name = sha256(json.dumps([_revision(kind == "yaml"), kind, key], separators=(",", ":")).encode()).hexdigest()
    return Path(os.environ["RULEKIT_CACHE_DIR"]) / kind / name[:2] / name


def get(kind, key):
    if not enabled():
        return None
    path = _path(kind, key)
    try:
        checksum, payload = path.read_bytes().split(b"\n", 1)
        if sha256(path.name.encode() + payload).hexdigest().encode() == checksum:
            data = json.loads(zlib.decompress(payload))
            COUNTS[kind, "hit"] += 1
            return data
    except (OSError, ValueError, RecursionError, zlib.error):
        pass
    COUNTS[kind, "miss"] += 1
    return None


def put(kind, key, data):
    if not enabled():
        return
    path = _path(kind, key)
    try:
        payload = zlib.compress(
            json.dumps(data, separators=(",", ":"), allow_nan=False).encode(), level=1
        )
        checksum = sha256(path.name.encode() + payload).hexdigest().encode()
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            try:
                stream.write(checksum + b"\n" + payload)
                stream.close()
                os.replace(stream.name, path)
            finally:
                Path(stream.name).unlink(missing_ok=True)
    except (OSError, TypeError, ValueError, RecursionError):
        # Unsupported YAML types or a read-only cache cannot affect correctness.
        COUNTS[kind, "bypass"] += 1
