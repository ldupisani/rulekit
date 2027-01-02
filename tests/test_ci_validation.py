"""The local and hosted gates retain independent, blocking outcomes."""
from pathlib import Path
import subprocess
import sys

import pytest
from ruamel.yaml import YAML

from rulekit.validation import ci, clean, packs


def test_python_lint_rejects_unused_imports_without_editing_files(tmp_path):
    command = [sys.executable, *ci.checks()["lint-python"]]
    script = tmp_path / "example.py"
    script.write_text("import math\n")
    failed = subprocess.run(command, cwd=tmp_path, capture_output=True, text=True)
    assert failed.returncode == 1 and "F401" in failed.stdout
    assert script.read_text() == "import math\n"
    script.write_text("import math\n\narea = math.pi\n")
    subprocess.run(command, cwd=tmp_path, check=True)


def test_ci_offers_each_lint_and_uses_an_independent_determinism_run():
    targets = ci.checks()
    assert set(ci.LINT) <= set(packs.COMPILE)
    for name in ci.LINT:
        assert targets[f"lint-{name}"][-4:] == ["--project", f"projects/{name}", "lint", "--fail-on-warning"]
    assert "--compile-only" in targets["compile"]
    assert "--twice" in targets["determinism"]
    assert ci.environment("determinism")["RULEKIT_TEST_CACHE"] == "0"
    assert "-n" in targets["synthetic"]
    jobs = YAML(typ="safe").load(Path(".github/workflows/ci.yml").read_text())["jobs"]
    assert jobs["validation"]["strategy"]["fail-fast"] is False
    assert "validation" in jobs["check"]["needs"]


def test_independent_projects_still_report_after_compile_and_lint_failures(monkeypatch):
    compiled, linted = [], []
    monkeypatch.setattr(packs, "COMPILE", ("broken", "invalid", "raises", "valid"))
    monkeypatch.setattr(packs, "LINT", packs.COMPILE)

    class Session:
        def project(self, root):
            compiled.append(root.name)
            if root.name == "broken":
                raise ValueError("bad manifest")
            return root.name

    def lint(name, **kwargs):
        linted.append(name)
        if name == "raises":
            raise RuntimeError("failed check")
        return int(name == "invalid")

    monkeypatch.setattr(packs, "lint_project", lint)
    assert packs.validate(Session()) == 1
    assert compiled == list(packs.COMPILE)
    assert linted == ["invalid", "raises", "valid"]


def test_clean_export_excludes_even_explicitly_listed_corpus_inputs(tmp_path, monkeypatch):
    source, checkout = tmp_path / "source", tmp_path / "checkout"
    names = ["tests/test_new.py", "projects/demo/project.yaml", "projects/demo/data/discard",
             "projects/demo/snapshots/before.json", "untagged.parquet"]
    for name in names:
        path = source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("synthetic")
    monkeypatch.setattr(clean, "git", lambda *a, **kw: "\0".join(names + ["removed.py"]).encode())
    clean.export_sources(source, checkout)
    exported = {str(path.relative_to(checkout)) for path in checkout.rglob("*") if path.is_file()}
    assert exported == set(names[:2])


def test_shared_warnings_block_every_project_and_print_once(monkeypatch, tmp_path, capsys):
    from types import SimpleNamespace

    from rulekit.cli import lint_project
    from rulekit.lint import checks, overlap
    from rulekit.lint.overlap import Finding

    project = SimpleNamespace(root=tmp_path, registry=object(), packs=[])
    monkeypatch.setattr(packs, "COMPILE", ("left", "right"))
    monkeypatch.setattr(packs, "LINT", packs.COMPILE)
    monkeypatch.setattr(overlap, "lint_overlaps", lambda reg: [])
    findings = [Finding("info", "context", "inspection only")]
    monkeypatch.setattr(checks, "lint_checks", lambda reg: findings)
    assert lint_project(project, fail_on_warning=True) == 0
    findings.append(Finding("warning", "test-warning", "same finding"))
    assert lint_project(project) == 0
    assert lint_project(project, fail_on_warning=True) == 1
    capsys.readouterr()
    assert packs.validate(SimpleNamespace(project=lambda root: project)) == 1
    output = capsys.readouterr().out
    assert output.count("same finding") == 1
    assert "projects: left, right" in output
    assert output.count("1 warnings") == 2
    assert "inspection only" not in output


@pytest.mark.parametrize("local", ["data/rows", "snapshots/summary", "other/source.parquet"])
def test_synthetic_ci_requires_an_isolated_checkout(tmp_path, local):
    project = tmp_path / "projects" / "sample"
    project.mkdir(parents=True)
    ci.require_data_free(tmp_path)
    path = project / local
    path.parent.mkdir()
    path.touch()
    with pytest.raises(ValueError, match="data-free"):
        ci.require_data_free(tmp_path)
