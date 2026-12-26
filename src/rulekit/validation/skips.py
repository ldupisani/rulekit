"""Controller-side pytest gate for the exact data-dependent checks, including xdist."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from .corpora import CHECKS, absence_reason


def pytest_addoption(parser):
    parser.addoption("--corpus-policy", choices=("isolated", "local", "focused"), default="focused")
    parser.addoption("--skip-report", type=Path)


def pytest_configure(config):
    if not hasattr(config, "workerinput"):
        config.pluginmanager.register(SkipAudit(config.getoption("corpus_policy")))


class SkipAudit:
    def __init__(self, policy):
        self.policy = policy
        self.checks = {}
        self.violations = []

    def reject(self, nodeid, reason):
        self.violations.append({"nodeid": nodeid, "reason": reason})

    def pytest_collectreport(self, report):
        if report.skipped:
            self.reject(report.nodeid, "unexpected collection skip")

    def pytest_runtest_logreport(self, report):
        nodeid = report.nodeid
        if nodeid not in CHECKS:
            if report.skipped:
                self.reject(nodeid, f"unexpected {report.when} skip")
            return
        if report.failed:
            self.checks[nodeid] = {"status": "failed"}
            return
        if not report.skipped and report.when != "call":
            return
        labels = [f"{name}/{split}" for name, splits in CHECKS[nodeid].items() for split in splits]
        # Require the fixture's actual input check, even on a passing local run.
        evidence = dict(report.user_properties).get("rulekit_inputs")
        if report.skipped:
            reason = absence_reason(labels)
            if (report.when != "setup" or evidence != {"inputs": labels, "available": False}
                    or not isinstance(report.longrepr, (list, tuple))
                    or report.longrepr[2] != f"Skipped: {reason}"):
                self.reject(nodeid, "skip without verified absence of the declared inputs")
                return
            self.checks[nodeid] = {"status": "skipped", "inputs": labels, "reason": reason}
        elif evidence != {"inputs": labels, "available": True}:
            self.reject(nodeid, "missing corpus input verification")
        else:
            self.checks[nodeid] = {"status": "passed", "inputs": labels}
            if self.policy == "isolated":
                self.reject(nodeid, "corpus inputs present in data-free CI")

    def pytest_sessionfinish(self, session, exitstatus):
        if self.policy != "focused":
            for nodeid in sorted(CHECKS.keys() - self.checks.keys()):
                self.reject(nodeid, "missing required integrity check")
        destination = session.config.getoption("skip_report")
        if destination:
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(json.dumps({
                "policy": self.policy, "checks": self.checks, "violations": self.violations,
            }, indent=2, sort_keys=True) + "\n")
        if self.violations and exitstatus == pytest.ExitCode.OK:
            session.exitstatus = pytest.ExitCode.TESTS_FAILED

    def pytest_terminal_summary(self, terminalreporter):
        if self.checks or self.violations:
            terminalreporter.section("Corpus integrity and skip audit")
        for nodeid, record in sorted(self.checks.items()):
            terminalreporter.write_line(f"{nodeid} — {record.get('reason', record['status'])}")
        for issue in self.violations:
            terminalreporter.write_line(f"ERROR {issue['nodeid']} — {issue['reason']}", red=True)
