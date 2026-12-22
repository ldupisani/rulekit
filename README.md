# RuleKit

Grammar-driven reading and reasoning engine: a deterministic Python kernel
executing declarative YAML language and domain packs, with no LLM in the
runtime path.

RuleKit prioritizes **precision before coverage**. Every committed answer must
be backed by explicit linguistic evidence, preserved participant/temporal/scope
identity, and full value accounting. Unsupported phrasing, ambiguous
references, missing evidence, or conflicting assertions produce an inspectable
decline or clarification rather than a guess.

## Quickstart

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```sh
uv sync --all-extras --dev

# Run 71 shared cases and 12 mixed questions with a fresh-process determinism check
uv run rulekit --project projects/curated bench --slice suite --twice

# Solve a single question from the CLI
uv run rulekit --project projects/curated solve "Aven has 4 apples. Mara gives Aven 3 apples. How many apples does Aven have?"

# Lint rule packs for overlaps, dead literals, and consumer/fact cross-references
uv run rulekit --project projects/curated lint

# Launch the local Designer authoring & inspection workbench
uv run rulekit --project projects/curated serve

# Run the Generate & initial-review workbench as an MCP stdio server for agents
uv run rulekit --project projects/curated mcp

# Run the synthetic test suite
uv run pytest -n 4 --dist=worksteal
```

## MCP Client Configuration (Generate Workbench)

Expose RuleKit's headless Generate and append-only review tools to any MCP
client (Antigravity, Claude Code, Codex, Cursor, etc.):

```json
{
  "mcpServers": {
    "rulekit-generation": {
      "command": "uv",
      "args": ["run", "rulekit", "--project", "projects/curated", "mcp"]
    }
  }
}
```

## Minimal Python API

```python
from pathlib import Path
from rulekit import load_project, solve

project = load_project(Path("projects/curated"))
result = solve(
    "Aven has 4 apples. Mara gives Aven 3 apples. How many apples does Aven have?",
    project.registry,
)
print(result.value, result.answer.reason)
```

## Documentation

- [Reference index](docs/README.md) — full documentation map
- [Architecture](docs/architecture.md) — runtime stages, representations, and boundaries
- [YAML authoring reference](docs/yaml-reference.md) — packs, categories, rules, asks, and schemas
- [Testing & measurement](docs/methodology.md) — synthetic evidence, regression gates, and the DEV/TEST firewall
- [Design constraints & failure modes](docs/negative-results.md) — rationale behind the engine's safety invariants
- [Project instructions & constitution](CLAUDE.md) — binding development rules and commands
