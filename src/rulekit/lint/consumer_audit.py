"""Inspect registered handlers independently of module layout and decorator formatting."""

from __future__ import annotations

import ast
import inspect
from dataclasses import dataclass
from functools import lru_cache
from textwrap import dedent

from ..kernel.consumers import CONSUMER_CONTRACTS, CONSUMERS


@dataclass(frozen=True)
class HandlerAudit:
    guards: frozenset[str]
    batch_kinds: frozenset[str]


@lru_cache(maxsize=None)
def inspect_handler(handler):
    """Find literal evidence reads and guard sites, including shared local helpers."""
    guards, kinds, seen = set(), set(), set()
    pending = [handler]
    while pending:
        function = pending.pop()
        if function in seen:
            continue
        seen.add(function)
        tree = ast.parse(dedent(inspect.getsource(function)))
        for node in ast.walk(tree):
            if isinstance(node, ast.Compare) and getattr(node.left, "attr", "") == "kind":
                for value in node.comparators:
                    kinds.update(
                        v.value
                        for v in ast.walk(value)
                        if isinstance(v, ast.Constant) and isinstance(v.value, str)
                    )
            if not isinstance(node, ast.Call):
                continue
            callee = ast.unparse(node.func)
            if callee in {"decline", "Selection.blocked"} and node.args:
                reason = node.args[0]
            elif (
                callee == "Answer" and len(node.args) >= 3 and getattr(node.args[0], "value", "") == "decline"
            ):
                reason = node.args[2]
            else:
                helper = function.__globals__.get(callee)
                if inspect.isfunction(helper) and helper.__module__ == function.__module__:
                    pending.append(helper)
                continue
            # The key survives moves, formatting and changing operand values.
            guards.add(f"{function.__name__}/{ast.unparse(reason)}")
    return HandlerAudit(frozenset(guards), frozenset(kinds))


def domain_audits():
    """Check each handler against its own declaration, never a sibling's union."""
    for name, contract in CONSUMER_CONTRACTS.items():
        paths = [(CONSUMERS[name], contract.direct_batch_kinds)]
        paths.extend((p.handler, p.batch_kinds) for p in contract.projections)
        for handler, declared in paths:
            if handler.__module__.startswith("rulekit.domains."):
                yield name, handler, frozenset(declared), inspect_handler(handler)


def consumer_guards(name):
    handlers = [CONSUMERS[name], *(p.handler for p in CONSUMER_CONTRACTS[name].projections)]
    return frozenset().union(*(inspect_handler(fn).guards for fn in handlers))


def _strings(expr):
    """Read literal values, excluding arbitrary nested expressions and log labels."""
    if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
        yield expr.value
    elif isinstance(expr, (ast.Tuple, ast.List, ast.Set)):
        for item in expr.elts:
            yield from _strings(item)


def legacy_kind_reads(tree: ast.Module) -> set[str]:
    """Recognize remaining kernel read idioms. New domains must declare every kind."""
    kinds = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare) and (
            getattr(node.left, "attr", "") == "kind" or getattr(node.left, "id", "") == "kind"
        ):
            for value in node.comparators:
                kinds.update(_strings(value))
        elif isinstance(node, ast.Assign) and any(
            getattr(t, "id", "").lower() == "kinds" for t in node.targets
        ):
            kinds.update(_strings(node.value))
        elif isinstance(node, ast.Call):
            if getattr(node.func, "attr", "") in ("select", "one") and node.args:
                kinds.update(_strings(node.args[0]))
            elif isinstance(node.func, ast.Name) and node.func.id == "purchase_lines":
                for arg in node.args[2:]:
                    kinds.update(_strings(arg))
            elif isinstance(node.func, ast.Name) and node.func.id == "closed_batch_rows":
                for arg in node.args[1:]:
                    if isinstance(arg, ast.Dict):
                        for key in arg.keys:
                            kinds.update(_strings(key))
    return kinds
