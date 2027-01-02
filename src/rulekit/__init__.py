"""RuleKit: deterministic grammar-driven reading and reasoning engine.

This module exposes the minimal public Python facade. Internal kernel,
generation, harness, and server modules are not a promised stable API.
"""

from __future__ import annotations

from .data.project import Project, load_project
from .data.registry import Registry
from .kernel.answer import Answer
from .kernel.engine import Result, analyze, solve

# Assemble built-in domains here. Kernel code uses only the consumer registry.
from .domains import arithmetic as _arithmetic  # noqa: F401

__all__ = [
    "Answer",
    "Project",
    "Registry",
    "Result",
    "analyze",
    "load_project",
    "solve",
]
