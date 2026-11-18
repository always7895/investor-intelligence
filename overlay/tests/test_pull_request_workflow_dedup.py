"""Retired CI cannot enqueue duplicate or replacement runners."""
from __future__ import annotations
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def trigger_header(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    if "\npermissions:\n" not in text:
        raise AssertionError("permissions boundary is missing")
    return text.split("\npermissions:\n", 1)[0]


class PullRequestWorkflowDedupTests(unittest.TestCase):
    def test_every_retired_workflow_has_only_manual_dispatch(self):
        files = sorted((ROOT / ".github/workflows").glob("*.yml"))
        self.assertEqual(len(files), 18)
        for path in files:
            with self.subTest(workflow=path.name):
                header = trigger_header(path)
                self.assertEqual(re.findall(r"^  ([a-z_]+):", header, re.M), ["workflow_dispatch"])
                for event in ("push", "pull_request", "pull_request_target", "schedule", "workflow_run"):
                    self.assertNotIn("\n  " + event + ":", header)

    def test_every_job_is_disabled_before_runner_assignment(self):
        for path in sorted((ROOT / ".github/workflows").glob("*.yml")):
            with self.subTest(workflow=path.name):
                jobs = path.read_text(encoding="utf-8").split("\njobs:\n", 1)[1]
                blocks = re.split(r"(?=^  [a-zA-Z_][a-zA-Z0-9_-]*:\s*$)", jobs, flags=re.M)
                for block in filter(str.strip, blocks):
                    self.assertEqual(re.findall(r"^    if: (.+)$", block, re.M), ["${{ false }}"])
                    self.assertRegex(block, r"    runs-on: \[self-hosted, Windows, X64, investor-intelligence(?:-reviewed)?\]")
                    self.assertNotRegex(block, r"(?m)^    (uses:|runs-on:.*(?:ubuntu|macos|windows-latest|\$\{))")

    def test_historical_validation_steps_remain_read_only_and_unqualified(self):
        workflow = (ROOT / ".github/workflows/v213-r75-release.yml").read_text(encoding="utf-8")
        for marker in ("LINE_PUSH_ENABLED: 'false'", "PRODUCTION_MUTATION_BY_CI: 'false'",
                       "contents: read", "persist-credentials: false", "release_qualified=false"):
            self.assertIn(marker, workflow)
        self.assertNotIn("gh release create", workflow)
        self.assertIn("scripts/documentation_boundary_gate.py", (ROOT / ".github/workflows/line-kv-isolation-audit.yml").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
