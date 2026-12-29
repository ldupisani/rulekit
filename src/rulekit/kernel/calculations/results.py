"""Traceable intermediate values and project-scoped model choices."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Computed:
    value: object
    steps: tuple = ()
    conventions: tuple = ()
    unit: str = ""
    structured: dict | None = None


def conventions(reg, kind, *keys):
    if not reg.notation:
        return ()
    table = reg.notation.conventions.get(kind, {})
    return tuple((table[k].id, table[k].description) for k in dict.fromkeys(keys) if k in table)


def assumptions(ctx, kind, *keys):
    from ..answer import AnswerAssumption

    return tuple(
        AnswerAssumption(key, note, (ctx.question.sentence_index,))
        for key, note in conventions(ctx.reg, kind, *keys)
    )
