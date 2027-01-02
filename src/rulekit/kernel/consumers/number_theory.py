"""`number-theory` — gcd / lcm / factorial / combinations.

Shared arithmetic for direct and declared operands.
"""

from __future__ import annotations

import math

from . import ConsumerContext, consumer


@consumer("number-theory", batch_kinds=(), fact_kinds=())
def number_theory(ctx: ConsumerContext):
    from ..answer import Answer

    # "What is the GCD of 24 and 36?" / "7 factorial" / "8 choose 3" — dispatch
    # on the operation sub-category to a general math function. Integer inputs;
    # both bind ask slots (value-accounting satisfied). Definitive-or-decline:
    # a binary op with no second operand, or a non-integer input, declines.
    op = ctx.query.get("op", "")
    try:
        x_f = float(ctx.query.get("x"))
        y_raw = ctx.query.get("y")
        y_f = float(y_raw) if y_raw not in (None, "") else None
    except (TypeError, ValueError):
        return Answer("decline", None, f"{op!r} needs integer inputs")
    if not x_f.is_integer() or (y_f is not None and not y_f.is_integer()):
        return Answer("decline", None, f"{op!r} needs integer inputs")
    x = int(x_f)
    y = int(y_f) if y_f is not None else None
    action = next((key for key in ("gcd", "lcm", "factorial", "choose", "modulo")
                   if ctx.reg.word_in_category(op, "op_" + key)), None)
    if not action:
        return Answer("decline", None, f"unsupported operation {op!r}")
    result = integer_operation(action, x, y)
    if result is None:
        return Answer("decline", None, f"{op!r} not defined for the given inputs")
    return Answer("number", float(result), f"number-theory: {op} = {result}")


def integer_operation(action, x, y=None):
    if action == "factorial":
        return math.factorial(x) if 0 <= x <= 170 else None
    if y is None:
        return None
    if action == "choose":
        return math.comb(x, y) if 0 <= y <= x else None
    if action == "modulo":
        return x % y if y > 0 else None
    return {"gcd": math.gcd, "lcm": math.lcm}[action](x, y)
