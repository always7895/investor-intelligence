"""Native, offline bootstrap acceptance. No scheduled task is queried or run."""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BOOTSTRAP = ROOT / "scripts" / "ScheduledCollectorBootstrap.ps1"


def shells(case: unittest.TestCase) -> list[str]:
    found = [shutil.which(name) for name in ("powershell.exe", "pwsh.exe")]
    if not all(found):
        if os.environ.get("II_REQUIRE_NATIVE_SHELLS") == "1":
            case.fail("BOTH_NATIVE_SHELLS_REQUIRED")
        case.skipTest("Both native Windows shells are required")
    return found


class ScheduledCollectorBootstrapTests(unittest.TestCase):
    def test_child_receives_the_explicit_project_python(self):
        with tempfile.TemporaryDirectory(prefix="collector-bootstrap-") as tmp:
            for shell in shells(self):
                with self.subTest(shell=Path(shell).name):
                    env = dict(os.environ, PROJECT_PYTHON="deliberately-not-an-interpreter")
                    result = subprocess.run(
                        [shell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                         str(BOOTSTRAP), "-Python", sys.executable, "-RuntimeRoot", tmp,
                         "-SnapshotRoot", str(Path(tmp) / "explicit-snapshots"), "-ValidateOnly"],
                        capture_output=True, encoding="utf-8", errors="replace", timeout=60, env=env)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertIn("COLLECTOR_CHILD_PYTHON=PASS", result.stdout)
                    self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_task_action_without_noninteractive_is_refused_before_child(self):
        # Offline subprocess only; never query/run/mutate Windows Task Scheduler.
        with tempfile.TemporaryDirectory(prefix="collector-bootstrap-noni-") as tmp:
            for shell in shells(self):
                with self.subTest(shell=Path(shell).name):
                    result = subprocess.run(
                        [shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                         str(BOOTSTRAP), "-Python", sys.executable, "-RuntimeRoot", tmp,
                         "-SnapshotRoot", str(Path(tmp) / "synthetic-snapshots"), "-ValidateOnly"],
                        capture_output=True, encoding="utf-8", errors="replace", timeout=30)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("SEALED_FRESHNESS_ACTION_NONINTERACTIVE_REQUIRED",
                                  result.stdout + result.stderr)
                    self.assertNotIn("COLLECTOR_CHILD_PYTHON=PASS", result.stdout)
                    self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_missing_snapshot_root_is_refused_without_running_a_collector(self):
        with tempfile.TemporaryDirectory(prefix="collector-bootstrap-missing-") as tmp:
            for shell in shells(self):
                with self.subTest(shell=Path(shell).name):
                    result = subprocess.run(
                        [shell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                         str(BOOTSTRAP), "-Python", sys.executable, "-RuntimeRoot", tmp, "-ValidateOnly"],
                        capture_output=True, encoding="utf-8", errors="replace", timeout=30)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("SnapshotRoot", result.stdout + result.stderr)
                    self.assertNotIn("COLLECTOR_CHILD_PYTHON=PASS", result.stdout)
                    self.assertEqual(list(Path(tmp).iterdir()), [])


if __name__ == "__main__":
    unittest.main()
