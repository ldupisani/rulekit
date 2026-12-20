"""Resolve the shared scratch registry at call time, after test selection."""
from pathlib import Path

from rulekit.data.project import load_project


def scratch_registry():
    return load_project(Path(__file__).resolve().parents[1] / "projects/scratch").registry
