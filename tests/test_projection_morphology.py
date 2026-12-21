"""Pack-local structural probes, without any projection corpus or adapter."""
from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve
from rulekit.kernel.model import SemanticGraphEdge


@pytest.mark.parametrize("project,text,roles", [
    ("cogs", "Nora split.", {"theme"}),
    ("cogs", "Nora splits.", {"theme"}),
    ("cogs", "Nora splits a bell.", {"agent", "theme"}),
    ("cogs", "Nora splitting.", set()),
    ("cogs", "Nora splitting a bell.", set()),
    ("cogs", "A bell was splits.", set()),
    ("cogs", "A bell was split.", {"theme"}),
    ("pmb", "You run.", {"theme"}),
    ("pmb", "You ran.", {"theme"}),
    ("pmb", "Everybody runs.", {"theme"}),
    ("pmb", "You runs.", set()),
    ("pmb", "Nobody run.", set()),
    ("pmb", "You running.", set()),
    ("pmb", "Neris danced.", {"theme"}),
    ("pmb", "Neris saw a bell.", set()),
])
def test_role_licences_require_the_right_form(project, text, roles):
    reg = load_project(Path("projects") / project).registry
    result = solve(text, reg, tracing=False)
    edges = result.store.by_kind(SemanticGraphEdge)
    assert {e.label for e in edges if e.kind == "role"} == roles
    if not roles:
        assert not edges
