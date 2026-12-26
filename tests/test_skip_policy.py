"""Skip decisions are made by the pytest controller, including under work stealing."""
import json
import subprocess
import sys
from types import SimpleNamespace

import pytest

from rulekit.validation.ci import skip_gate
from rulekit.validation.corpora import CHECKS, absence_reason
from rulekit.validation.skips import SkipAudit


def _report(nodeid, present=False):
    labels = [f"{name}/{split}" for name, splits in CHECKS[nodeid].items() for split in splits]
    return SimpleNamespace(
        nodeid=nodeid, skipped=not present, failed=False, when="call" if present else "setup",
        user_properties=[("rulekit_inputs", {"inputs": labels, "available": present})],
        longrepr=("test.py", 1, f"Skipped: {absence_reason(labels)}"),
    )


def _finish(audit):
    session = SimpleNamespace(exitstatus=0, config=SimpleNamespace(getoption=lambda option: None))
    audit.pytest_sessionfinish(session, 0)
    return session.exitstatus


@pytest.mark.parametrize("change", ["identity", "reason", "phase", "evidence", "missing", "present"])
def test_an_equal_or_smaller_skip_count_is_insufficient(change):
    audit = SkipAudit("isolated")
    first = next(iter(CHECKS))
    for nodeid in CHECKS:
        report = _report(nodeid)
        if nodeid == first:
            if change == "identity":
                report.nodeid = "tests/test_other.py::test_unrelated"
            elif change == "reason":
                report.longrepr = ("test.py", 1, "Skipped: missing dependency")
            elif change == "phase":
                report.when = "call"
            elif change == "evidence":
                report.user_properties = []
            elif change == "missing":
                continue
            elif change == "present":
                report = _report(nodeid, present=True)
        audit.pytest_runtest_logreport(report)
    assert _finish(audit) == pytest.ExitCode.TESTS_FAILED


@pytest.mark.parametrize(("policy", "present"), [("isolated", False), ("local", True), ("local", False)])
def test_full_gate_requires_the_declared_set(policy, present):
    audit = SkipAudit(policy)
    for nodeid in CHECKS:
        audit.pytest_runtest_logreport(_report(nodeid, present))
    assert _finish(audit) == 0
    assert audit.checks.keys() == CHECKS.keys()


def test_xdist_blocks_unexpected_dependency_and_collection_skips(tmp_path):
    (tmp_path / "test_module.py").write_text(
        "import pytest\npytest.importorskip('missing_synthetic_module')\n"
    )
    (tmp_path / "test_session.py").write_text(
        "import pytest\n"
        "def test_runs(): pass\n"
        "def test_dependency(): pytest.skip('missing prerequisite')\n"
    )
    report = tmp_path / "audit.json"
    completed = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-n", "2", "--dist=worksteal",
         *skip_gate("focused", report)], cwd=tmp_path, capture_output=True, text=True,
    )
    assert completed.returncode == pytest.ExitCode.TESTS_FAILED, completed.stdout + completed.stderr
    result = json.loads(report.read_text())
    assert result["checks"] == {}
    assert {v["nodeid"] for v in result["violations"]} == {
        "test_module.py", "test_session.py::test_dependency",
    }
