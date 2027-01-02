"""Magnitude and dot product over independent, ordered coordinate sequences."""

import math

from ..answer import Answer
from ..evaluate import evaluate
from . import ConsumerContext, consumer


@consumer("vector", batch_kinds=(), fact_kinds=())
def vector(ctx: ConsumerContext):
    op = ctx.query.get("op", "")
    left = [float(v) for v in ctx.query.get("left", ())]
    right = [float(v) for v in ctx.query.get("right", ())]
    if op not in {"magnitude", "dot"}:
        return Answer("decline", None, f"unsupported operation {op!r}")
    if not left:
        return Answer("decline", None, f"no components to take the {op!r} of")
    if op == "dot" and len(left) != len(right):
        return Answer("decline", None, "a dot product needs two equal-length vectors")
    if op == "magnitude" and right:
        return Answer("decline", None, "a magnitude needs one vector")
    # Account for each occurrence, including repeated coordinates.
    evaluate(" + ".join(map(str, left + right)), {}, ctx.log, source="vector")
    if op == "magnitude":
        result = math.sqrt(sum(x * x for x in left))
    else:
        result = sum(a * b for a, b in zip(left, right, strict=True))
    return Answer("number", float(result), f"vector: {op} = {result}")
