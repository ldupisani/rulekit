"""Bounded algebra on validated expression trees. No source-text CAS interface."""

from fractions import Fraction
from functools import lru_cache
import json
from pathlib import Path
import re
import subprocess
import sys

from ..formal import Expression


def _tree(node, names, budget, depth=0, power=1, *, calls=False):
    budget[0] -= 1
    if not isinstance(node, Expression) or depth > 32 or budget[0] < 0:
        raise ValueError("invalid or deeply nested expression")
    if not node.children:
        if node.op in names:
            return node.op
        if not re.fullmatch(r"[+-]?\d{1,24}(?:\.\d{1,20})?", node.op):
            raise ValueError("undeclared symbol")
        q = Fraction(node.op)
        return [q.numerator, q.denominator]
    if calls and len(node.children) == 1 and node.op in {"sin", "cos", "exp"}:
        return [
            "call",
            node.op,
            _tree(node.children[0], names, budget, depth + 1, power, calls=True),
        ]
    if len(node.children) != 2 or node.op not in {"+", "-", "*", "/", "^", "="}:
        raise ValueError("unsupported operator")
    if node.op == "=" and depth:
        raise ValueError("nested equation")
    a, b = node.children
    if node.op == "^" and (b.children or not b.op.isdigit() or len(b.op) > 2 or int(b.op) > 12):
        raise ValueError("unsupported power")
    # Bound repeated powering before building a symbolic expression in the worker.
    exponent = power * max(1, int(b.op)) if node.op == "^" else power
    if exponent > 12:
        raise ValueError("nested power outside budget")
    return [
        node.op,
        _tree(a, names, budget, depth + 1, exponent, calls=calls),
        _tree(b, names, budget, depth + 1, power, calls=calls),
    ]


@lru_cache(maxsize=256)
def _run(request):
    # A cache hit only reuses a mathematical result. Scope, evidence,
    # provenance and user confirmation are rebuilt by the calling consumer.
    try:
        result = subprocess.run(
            [sys.executable, "-I", str(Path(__file__).with_name("_worker.py"))],
            input=request,
            capture_output=True,
            timeout=12,
            check=True,
        )
        output = json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise ValueError("symbolic worker unavailable or budget exceeded") from exc
    if "error" in output:
        raise ValueError(output["error"])
    return result.stdout


def compute(operation, expressions, symbols, *, target=None, bindings=None, **options):
    """Primitive equation requests. All numbers cross as exact integer pairs."""
    if operation not in {"solve", "system", "derivative", "second", "integral", "critical"}:
        raise ValueError("unsupported operation")
    if options.keys() - {"domain", "direction", "order", "after", "polynomial", "isolate"}:
        raise ValueError("unsupported constraint")
    if "after" in options:
        after = options["after"]
        if not (
            isinstance(after, (list, tuple))
            and len(after) == 2
            and all(isinstance(i, int) and i.bit_length() <= 512 for i in after)
            and after[1] > 0
        ):
            raise ValueError("invalid lower bound")
    names = sorted(set(symbols))
    if len(names) > 8 or any(len(k) != 1 or not k.isascii() or not k.isalpha() for k in names):
        raise ValueError("invalid variable declaration")
    if target is not None and target not in names:
        raise ValueError("unknown target")
    if not 1 <= len(expressions) <= 6:
        raise ValueError("expression count outside budget")
    values = {}
    for k, v in (bindings or {}).items():
        if k not in names or k == target or not isinstance(v, (int, Fraction)):
            raise ValueError("invalid substitution")
        if max(v.numerator.bit_length(), v.denominator.bit_length()) > 512:
            raise ValueError("substitution exceeds budget")
        values[k] = [v.numerator, v.denominator]
    request = json.dumps(
        dict(
            operation=operation,
            trees=[_tree(e, names, [128]) for e in expressions],
            symbols=names,
            target=target,
            bindings=values,
            options=options,
        ),
        sort_keys=True,
        allow_nan=False,
    ).encode()
    if len(request) > 12_288:
        raise ValueError("expression size outside budget")
    return json.loads(_run(request))


def evaluate(action, obj, **options):
    """Typed requests only. No source text, dynamic imports or callable names."""
    from .capabilities import CAPABILITIES
    from .objects import MathObject

    contract = CAPABILITIES.get(action)
    if (
        contract is None
        or not isinstance(obj, MathObject)
        or obj.kind != contract.objects[0]
        or len(obj.trees) > contract.budget
        or options.keys() - set(contract.options)
    ):
        raise ValueError("unsupported mathematical contract")
    if any(type(i) is not int or not 0 <= i <= 36 for i in obj.shape) or len(obj.shape) > 8:
        raise ValueError("invalid mathematical shape")
    enums = {
        "domain": {"real", "complex", "integer"},
        "sign": {"positive", "negative", "real"},
        "comparison": {"gt", "lt"},
        "side": {"left", "right"},
    }
    encoded = {}
    for name, value in options.items():
        if isinstance(value, str) and (
            (name in enums and value in enums[name]) or (name == "variable" and value in obj.names)
        ):
            encoded[name] = value
        elif name not in enums and name != "variable" and isinstance(value, (int, Fraction)):
            if max(value.numerator.bit_length(), value.denominator.bit_length()) > 512:
                raise ValueError("constraint exceeds budget")
            encoded[name] = [value.numerator, value.denominator]
        else:
            raise ValueError("unknown mathematical constraint")
    budget = [256]
    request = json.dumps(
        dict(
            operation="mathematics",
            symbols=obj.names,
            target=None,
            bindings={},
            trees=[_tree(e, obj.names, budget, calls=True) for e in obj.trees],
            options=dict(action=action, shape=obj.shape, **encoded),
        ),
        sort_keys=True,
        allow_nan=False,
    ).encode()
    if len(request) > 12288:
        raise ValueError("request exceeds budget")
    return json.loads(_run(request))
