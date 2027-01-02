"""Direct arithmetic on the operands of a declared question."""

from __future__ import annotations

import math

from . import ConsumerContext, consumer


@consumer("arithmetic", batch_kinds=(), fact_kinds=())
def arithmetic(ctx: ConsumerContext):
    from ..answer import Answer

    # The difg `arithmetic` domain: a NAMED operator applied to one or two
    # literal operands — "25 plus 17", "7 times 8", "2 to the power of 10",
    # "the square root of 144", "17 percent of 240". The operator was chosen
    # by the ask (rules/arithmetic-ops.yaml) and arrives as a structural
    # opcode in query['op']; this branch holds only the general FUNCTIONS, no
    # English word (constitution rule 1 — the operator words are YAML literals,
    # never enumerated here). Definitive-or-decline: divide-by-zero and the
    # square root of a negative decline rather than error.
    op = ctx.query.get("op", "")
    try:
        x = float(ctx.query.get("x"))
        y_raw = ctx.query.get("y")
        y = float(y_raw) if y_raw not in (None, "") else None
    except (TypeError, ValueError):
        return Answer("decline", None, f"{op!r} needs numeric inputs")
    if op == "add":
        result = x + y if y is not None else None
    elif op == "subtract":
        result = x - y if y is not None else None
    elif op == "multiply":
        result = x * y if y is not None else None
    elif op == "divide":
        from ..evaluate import evaluate

        result = (evaluate("x / y", {"x": x, "y": y}, ctx.log, source="arithmetic")
                  if y not in (None, 0.0) else None)
    elif op == "power":
        result = x ** y if y is not None else None
    elif op == "sqrt":
        result = math.sqrt(x) if x >= 0 else None
    elif op == "percent":
        result = x * y if y is not None else None
    elif op == "percent_change":
        # In a project with directional terms, distinguish the magnitude
        # of a named change from a request for its signed value.
        if ctx.reg.notation and ctx.match and "dir" in ctx.match.slots:
            from ...numeric import ExactNumber
            from ..calculations.values import relative

            direction = ctx.match.slots["dir"].features.get("lemma")
            action = ctx.reg.notation.terms["relative"].get((direction,))
            if not action or y is None:
                return Answer("decline", None, "missing change direction or endpoint")
            try:
                value = relative(ctx, {**ctx.query, "action": action})
            except ValueError as exc:
                return Answer("decline", None, str(exc))
            return Answer("number", ExactNumber(value), f"arithmetic: {action} = {value}%")
        # Projects without a directional policy use signed relative change.
        result = (y - x) / x * 100.0 if y is not None and x != 0.0 else None
    else:
        return Answer("decline", None, f"unsupported operation {op!r}")
    if result is None:
        return Answer("decline", None, f"{op!r} not defined for the given inputs")
    return Answer("number", result, f"arithmetic: {op} = {result}")
