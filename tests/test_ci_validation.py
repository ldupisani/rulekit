"""The local and hosted gates retain independent, blocking outcomes."""
from pathlib import Path

from ruamel.yaml import YAML

from rulekit.validation import ci, clean, packs


def test_ci_offers_each_lint_and_uses_an_independent_determinism_run():
    targets = ci.checks()
    assert set(ci.LINT) <= set(packs.COMPILE)
    for name in ci.LINT:
        assert targets[f"lint-{name}"][-3:] == ["--project", f"projects/{name}", "lint"]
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

    def lint(name):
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
