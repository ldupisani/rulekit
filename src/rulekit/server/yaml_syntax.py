"""Live YAML diagnostics for an unsaved document. Pack validation runs on save."""

from ruamel.yaml.constructor import DuplicateKeyError
from ruamel.yaml.error import YAMLError

from ..data.packs import parse_pack_yaml


def yaml_problems(content: str) -> list[dict]:
    """Report the first parser failure with a one-based editor location."""
    try:
        parse_pack_yaml(content)
    except (YAMLError, ValueError, OverflowError) as exc:
        mark = getattr(exc, "problem_mark", None)
        context = getattr(exc, "context_mark", None)
        # At EOF the useful location is the opening quote or collection.
        if context and (mark is None or mark.index >= len(content)):
            mark = context
        # The scanner reports forbidden characters as offsets, without a mark.
        offset = getattr(exc, "position", 0)
        line = mark.line + 1 if mark else content.count("\n", 0, offset) + 1
        column = mark.column + 1 if mark else offset - content.rfind("\n", 0, offset)
        message = getattr(exc, "problem", None) or str(exc)
        if getattr(exc, "context", None):
            message = f"{exc.context}, {message}"
        return [{
            "level": "error",
            "code": "duplicate-key" if isinstance(exc, DuplicateKeyError) else "yaml-syntax",
            "line": line,
            "column": column,
            "message": message,
        }]
    return []
