"""Resolve the shared scratch registry at call time, after test selection."""
from dataclasses import replace
from pathlib import Path

from rulekit.data.project import load_project


def scratch_registry():
    return load_project(Path(__file__).resolve().parents[1] / "projects/scratch").registry


def formal_registry(registry=None):
    """Controlled-language proofs opt in independently of the interactive default."""
    return replace(registry or scratch_registry(), bare_plural_reading="formal")
