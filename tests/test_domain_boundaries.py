"""Enforce the dependency direction and evidence declarations of built-in domains."""

import ast
from importlib.util import resolve_name
from pathlib import Path

from rulekit.lint.consumer_audit import contract_errors, domain_audits

ROOT = Path(__file__).resolve().parents[1] / "src" / "rulekit"


def imported_names(path, tree):
    package = ".".join(path.parent.relative_to(ROOT.parent).parts)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        if isinstance(node, ast.ImportFrom):
            target = resolve_name("." * node.level + (node.module or ""), package)
            yield from (target + "." + alias.name for alias in node.names)


def test_kernel_cannot_import_domain_code_or_gain_another_batch_resolver():
    kernel = ROOT / "kernel"
    for path in kernel.rglob("*.py"):
        tree = ast.parse(path.read_text())
        for name in imported_names(path, tree):
            assert not name.startswith("rulekit.domains."), (path, name)
        if path.parent != kernel:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name.startswith("resolve_"):
                assert not (node.returns and "Answer" in ast.unparse(node.returns)), (path, node.name)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if getattr(node.func.value, "attr", "") == "consumed_batch_keys":
                    # The common proof finalizer and the existing event scope gate.
                    assert path.name in {"composition_evidence.py", "event_scope.py"}, path


def test_domain_uses_consumer_registry_and_shared_operations_only():
    for path in (ROOT / "domains").rglob("*.py"):
        tree = ast.parse(path.read_text())
        for name in imported_names(path, tree):
            if name.startswith("rulekit.kernel.consumers."):
                assert name.removeprefix("rulekit.kernel.consumers.") in {
                    "consumer",
                    "when_any_batch",
                    "register_projection",
                    "register_delegate",
                    "dispatch_consumer",
                    "ConsumerContext",
                }, (path, name)
            if name.startswith("rulekit.kernel."):
                assert not name.split(".")[-1].startswith("_"), (path, name)
        # Calendar and currency vocabulary belongs in the pack. Restrict this
        # check to operands so explanations can still mention concrete units.
        for node in ast.walk(tree):
            if isinstance(node, ast.Compare):
                operands = [node.left, *node.comparators]
            elif isinstance(node, ast.Call):
                # Query field names are structural (e.g. the day slot).
                if ast.unparse(node.func) == "ctx.query.get":
                    continue
                operands = node.args
            else:
                continue
            for value in operands:
                if isinstance(value, ast.Constant):
                    assert value.value not in {"day", "week", "month", "year", "cent", "dollar"}, path


def test_domain_contracts_cover_their_own_reads_and_guard_inventory():
    guards = set()
    for name, handler, declared, audit in domain_audits():
        assert audit.batch_kinds <= declared, (name, handler.__name__, audit.batch_kinds - declared)
        guards.update(audit.guards)
    # Shared helpers appear once even if multiple projections call them.
    # Verify each intentional consolidation before lowering this floor.
    assert len(guards) >= 499


def test_all_registered_paths_declare_their_own_evidence():
    assert not list(contract_errors())
