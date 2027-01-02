"""Inspect registered handlers independently of module layout and decorator formatting."""

from __future__ import annotations

import ast
import inspect
from dataclasses import dataclass
from functools import lru_cache
from importlib import import_module
from importlib.util import resolve_name
from textwrap import dedent

from ..kernel import model
from ..kernel.consumers import CONSUMER_CONTRACTS, CONSUMERS


@dataclass(frozen=True)
class HandlerAudit:
    guards: frozenset[str]
    batch_kinds: frozenset[str]
    facts: frozenset[str]
    selectors: frozenset


def _values(node, bindings):
    if isinstance(node, ast.Name):
        return bindings.get(node.id, set())
    if isinstance(node, ast.Starred):
        return _values(node.value, bindings)
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return set().union(*(_values(x, bindings) for x in node.elts))
    if isinstance(node, ast.IfExp):
        return _values(node.body, bindings) | _values(node.orelse, bindings)
    return set(_strings(node))


def _symbols(tree, fn):
    symbols = dict(fn.__globals__)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            path = resolve_name(
                "." * node.level + (node.module or ""), fn.__globals__["__package__"]
            )
            # Local imports must resolve identically in a clean lint process
            # and after a solve. Do not import arbitrary project dependencies.
            if path.startswith(("rulekit.kernel.", "rulekit.domains.")):
                module = import_module(path)
                for alias in node.names:
                    symbols[alias.asname or alias.name] = getattr(module, alias.name, None)
    return symbols


def _is_batch(cls):
    return isinstance(cls, type) and issubclass(cls, model.BatchEvidence)


def _preorder(node):
    yield node
    for child in ast.iter_child_nodes(node):
        yield from _preorder(child)


def _read_sites(tree, fn):
    """Recognize selection APIs and literal discriminators in one callable."""
    bindings = {
        k: {s for s in v if isinstance(s, str)}
        for k, v in fn.__globals__.items()
        if k.isupper() and isinstance(v, (set, frozenset, list, tuple, dict))
    }
    facts, kinds = set(), set()
    nodes = list(_preorder(tree))
    # A number of other fact types also have a field named kind.
    symbols = _symbols(tree, fn)
    batches = any(isinstance(n, ast.Name) and _is_batch(symbols.get(n.id)) for n in nodes)
    for n in nodes:
        if isinstance(n, ast.Assign):
            vals = _values(n.value, bindings)
            for target in n.targets:
                if isinstance(target, ast.Name):
                    bindings.setdefault(target.id, set()).update(vals)
        elif isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name) and n.value is not None:
            bindings.setdefault(n.target.id, set()).update(_values(n.value, bindings))
    # Other typed records (for instance notation declarations) can
    # discriminate on .kind within the same loop as BatchEvidence.
    nonbatch = set()
    for test in nodes:
        if not isinstance(test, ast.BoolOp) or not isinstance(test.op, ast.And):
            continue
        for check in test.values:
            if (
                isinstance(check, ast.Call)
                and getattr(check.func, "id", "") == "isinstance"
                and len(check.args) == 2
                and isinstance(check.args[1], ast.Name)
                and not _is_batch(symbols.get(check.args[1].id))
            ):
                nonbatch.update(
                    c
                    for c in test.values
                    if isinstance(c, ast.Compare)
                    and isinstance(c.left, ast.Attribute)
                    and ast.unparse(c.left.value) == ast.unparse(check.args[0])
                )
    for n in nodes:
        if (
            isinstance(n, ast.Compare)
            and n not in nonbatch
            and getattr(n.left, "attr", None) == "kind"
        ):
            for v in n.comparators:
                kinds.update(_values(v, bindings))
        if not isinstance(n, ast.Call):
            continue
        name = getattr(n.func, "id", None) or getattr(n.func, "attr", None)
        if name in {"by_kind", "isinstance"} and n.args:
            for value in ast.walk(n.args[-1]):
                if isinstance(value, ast.Name):
                    cls = symbols.get(value.id, getattr(model, value.id, None))
                    if (
                        isinstance(cls, type)
                        and issubclass(cls, model.Fact)
                        and not issubclass(cls, model.BatchEvidence)
                    ):
                        facts.add(cls.__name__)
        if isinstance(n.func, ast.Attribute) and name in ("select", "one") and n.args:
            kinds.update(_values(n.args[0], bindings))
            batches = True
        if name == "when_any_batch":
            batches = True
            for arg in n.args:
                kinds.update(_values(arg, bindings))
        if name in ("scoped_measurements", "purchase_lines", "closed_batch_rows"):
            batches = True
            for arg in n.args[1:]:
                for key in arg.keys if isinstance(arg, ast.Dict) else [arg]:
                    kinds.update(_values(key, bindings))
    return batches, kinds, facts


@lru_cache(maxsize=None)
def inspect_handler(handler):
    """Follow unwrapped local helpers and retain imported selector dependencies."""
    guards, kinds, facts, selectors, seen = set(), set(), set(), set(), set()
    pending = [inspect.unwrap(handler)]
    batch_modules = set()
    possible_kinds = {}
    while pending:
        function = pending.pop()
        if function in seen:
            continue
        seen.add(function)
        tree = ast.parse(dedent(inspect.getsource(function)))
        # A stacked decorator belongs to its registration, not the function body.
        for definition in tree.body:
            if isinstance(definition, ast.FunctionDef):
                definition.decorator_list = []
        reads_batches, reads, types = _read_sites(tree, function)
        if reads_batches:
            batch_modules.add(function.__module__)
        symbols = _symbols(tree, function)
        # Helpers handling only an unrelated discriminator on a local
        # record (e.g. the calculation frame) have no batch input.
        params = set(inspect.signature(function).parameters)
        if reads_batches or any(
            isinstance(n, ast.Attribute)
            and n.attr == "kind"
            and getattr(n.value, "id", None) in params
            for n in ast.walk(tree)
        ):
            possible_kinds.setdefault(function.__module__, set()).update(reads)
        facts.update(types)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            callee = ast.unparse(node.func)
            if callee in {"decline", "Selection.blocked"} and node.args:
                reason = node.args[0]
            elif (
                callee == "Answer"
                and len(node.args) >= 3
                and getattr(node.args[0], "value", "") == "decline"
            ):
                reason = node.args[2]
            else:
                helper = symbols.get(callee)
                if inspect.isfunction(helper) and helper is not function:
                    if getattr(helper, "evidence", None) is not None:
                        selectors.add(helper)
                    elif helper.__module__ == function.__module__ or helper.__module__.startswith(
                        "rulekit.kernel.consumers."
                    ):
                        pending.append(helper)
                continue
            guards.add(f"{function.__name__}/{ast.unparse(reason)}")
    # A batch in one consumer does not turn .kind on a GroupClaim in
    # an imported collection helper into another batch discriminator.
    for module in batch_modules:
        kinds.update(possible_kinds.get(module, ()))
    return HandlerAudit(
        frozenset(guards),
        frozenset(kinds),
        frozenset(facts),
        frozenset(selectors),
    )


def registered_paths():
    for name, contract in CONSUMER_CONTRACTS.items():
        yield name, "direct", CONSUMERS[name], contract.evidence
        for p in contract.projections:
            yield name, p.role, p.handler, p.evidence


def undeclared_reads(handler, evidence):
    audit = inspect_handler(handler)
    missing = set(audit.batch_kinds) - set(evidence.kinds(include_checks=True))
    missing.update(audit.facts - set(evidence.fact_names()))
    selectors = {fn for part in evidence.dependencies() for fn in part.selectors}
    missing.update(fn.__name__ for fn in audit.selectors - selectors)
    return missing


def domain_audits():
    """Check each handler against its own declaration, never a sibling's union."""
    for name, _, handler, evidence in registered_paths():
        if handler.__module__.startswith("rulekit.domains."):
            yield (
                name,
                handler,
                frozenset(evidence.kinds(include_checks=True)),
                inspect_handler(handler),
            )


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


@lru_cache(maxsize=None)
def applicability_reads(name, handler):
    """Inspect just this registration's predicate, including stacked decorators."""
    fn = inspect.unwrap(handler)
    tree = ast.parse(dedent(inspect.getsource(fn)))
    for node in ast.walk(tree):
        if (
            not isinstance(node, ast.Call)
            or not node.args
            or getattr(node.args[0], "value", None) != name
        ):
            continue
        for keyword in node.keywords:
            if keyword.arg not in {"applicable", "applicable_query"}:
                continue
            predicate = keyword.value
            if isinstance(predicate, ast.Name):
                audit = inspect_handler(fn.__globals__[predicate.id])
                return audit.batch_kinds, audit.facts
            _, kinds, facts = _read_sites(predicate, fn)
            return frozenset(kinds), frozenset(facts)
    return frozenset(), frozenset()


def contract_errors():
    """Audit every direct handler, projection and reusable selector independently."""
    from ..kernel.consumers import APPLICABILITY
    from ..kernel.operands import Declaration

    known = {
        cls.__name__
        for cls in vars(model).values()
        if isinstance(cls, type) and issubclass(cls, model.Fact) and not _is_batch(cls)
    }
    known.add(Declaration.__name__)
    seen = set()
    for name, role, handler, evidence in registered_paths():
        missing = undeclared_reads(handler, evidence)
        missing.update(set(evidence.fact_names()) - known)
        if role == "direct" and name in APPLICABILITY:
            kinds, facts = applicability_reads(name, handler)
            missing.update(kinds - set(evidence.triggers))
            missing.update(facts - set(evidence.fact_names()))
        if role != "direct":
            for projection in CONSUMER_CONTRACTS[name].projections:
                if (
                    projection.role == role
                    and projection.handler is handler
                    and projection.applicable is not None
                ):
                    predicate = inspect_handler(projection.applicable)
                    missing.update(predicate.batch_kinds - set(evidence.triggers))
                    missing.update(predicate.facts - set(evidence.fact_names()))
        if missing:
            yield name, role, handler, missing
        for part in evidence.dependencies():
            for selector in part.selectors:
                if selector not in seen:
                    seen.add(selector)
                    if unknown := undeclared_reads(selector, selector.evidence):
                        yield name, "selector", selector, unknown
