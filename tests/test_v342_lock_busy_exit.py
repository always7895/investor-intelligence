"""v3.4.2 scheduled runner: a busy operation lock is a FAILED run (exit 75), never a silent success.

Every case runs a COPY of the runner in a temporary runtime root. The copy of
scripts/v213_operation_lock.ps1 carries a unique test mutex name instead of the
production-named operation mutex, so no test ever opens, waits on or creates the
production mutex. Only the Windows PowerShell 5.1 host is used.
"""
from __future__ import annotations

import hashlib
import itertools
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "scripts" / "run_production_sealed_refresh.ps1"
LOCK = ROOT / "scripts" / "v213_operation_lock.ps1"
PRODUCTION_LITERAL = b"'Local\\InvestorIntelligence_V213_R75_OPERATION'"
PRODUCTION_FRAGMENT = b"InvestorIntelligence_V213_R75_OPERATION"
FAILED_LINE = "V342_SCHEDULED_REFRESH_FAILED phase=LOCK code=V342_OPERATION_LOCK_BUSY pointer_state=NOT_ATTEMPTED"
SKIPPED_LINE = "SEALED_REFRESH_SKIPPED phase=LOCK maintenance=NOT_ADMITTED busy=True"
STATUS_LINE = '{"status":"STUB_CYCLE_OK"}'
POWERSHELL = shutil.which("powershell.exe") or shutil.which("powershell")
COUNTER = itertools.count(1)

STUB_CYCLE = (
    "import os, sys\n"
    "with open(os.environ['II_TEST_MARKER'], 'a', encoding='utf-8') as handle:\n"
    "    handle.write('invoked\\n')\n"
    f"print('{STATUS_LINE}')\n"
)

# Holds the test mutex in the main thread; with ABANDON a worker thread acquires it and ends without releasing,
# so the surviving handle sees an abandoned mutex.
HELPER = r'''
param([string]$Name,[string]$Ready,[string]$Release,[string]$Mode)
$ErrorActionPreference = 'Stop'
$m = New-Object Threading.Mutex($false, $Name)
if ($Mode -eq 'abandon') {
    Add-Type -TypeDefinition 'using System.Threading; public static class AbandonHelper { public static void Run(Mutex m) { Thread t = new Thread(delegate() { m.WaitOne(); }); t.Start(); t.Join(); } }'
    [AbandonHelper]::Run($m)
} else {
    if (-not $m.WaitOne(0)) { throw 'HELPER_NOT_ACQUIRED' }
}
Set-Content -LiteralPath $Ready -Value 'ready'
$deadline = (Get-Date).AddSeconds(120)
while (-not (Test-Path -LiteralPath $Release) -and (Get-Date) -lt $deadline) { Start-Sleep -Milliseconds 100 }
if ($Mode -ne 'abandon') { try { $m.ReleaseMutex() } catch {} }
$m.Dispose()
'''


def powershell_env() -> dict:
    env = dict(os.environ)
    env["PSModulePath"] = os.pathsep.join([
        os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "WindowsPowerShell", "Modules"),
        os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "system32", "WindowsPowerShell", "v1.0", "Modules"),
    ])
    env["PROJECT_PYTHON"] = sys.executable
    return env


def snapshot(root: Path) -> dict:
    rows = {}
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root).as_posix()
        rows[rel] = "<dir>" if path.is_dir() else hashlib.sha256(path.read_bytes()).hexdigest()
    return rows


@unittest.skipUnless(os.name == "nt" and POWERSHELL, "Windows PowerShell 5.1 required")
class LockBusyExitTests(unittest.TestCase):
    def setUp(self) -> None:
        self.base = Path(tempfile.mkdtemp(prefix="ii-lockbusy-"))
        self.addCleanup(shutil.rmtree, self.base, True)
        self.root = self.base / "runtime"
        self.helper_dir = self.base / "helper"
        self.marker = self.base / "marker.txt"
        scripts = self.root / "scripts"
        scripts.mkdir(parents=True)
        (self.root / "data" / "cache").mkdir(parents=True)
        self.helper_dir.mkdir()
        self.mutex = f"Local\\IIHarnessTest_{os.getpid()}_{next(COUNTER)}_{time.monotonic_ns()}"
        self.assertNotIn("InvestorIntelligence", self.mutex)
        shutil.copyfile(RUNNER, scripts / RUNNER.name)
        original = LOCK.read_bytes()
        self.assertEqual(original.count(PRODUCTION_LITERAL), 1)
        copy = original.replace(PRODUCTION_LITERAL, ("'" + self.mutex + "'").encode("ascii"))
        self.assertNotIn(PRODUCTION_FRAGMENT, copy)
        # The copy differs from the original only in that one literal (one line).
        diff = [(a, b) for a, b in zip(original.splitlines(), copy.splitlines()) if a != b]
        self.assertEqual(len(original.splitlines()), len(copy.splitlines()))
        self.assertEqual(len(diff), 1)
        self.assertEqual(diff[0][0].replace(PRODUCTION_LITERAL, b"X"), diff[0][1].replace(("'" + self.mutex + "'").encode(), b"X"))
        (scripts / LOCK.name).write_bytes(copy)
        (scripts / "v342_cycle.py").write_text(STUB_CYCLE, encoding="utf-8")
        (self.helper_dir / "helper.ps1").write_text(HELPER, encoding="utf-8")
        self.helpers: list[subprocess.Popen] = []
        self.addCleanup(self.stop_helpers)
        self.release = self.helper_dir / "release.flag"

    def stop_helpers(self) -> None:
        self.release.write_text("x", encoding="utf-8")
        for proc in self.helpers:
            try:
                proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                proc.kill()
            for stream in (proc.stdout, proc.stderr):
                if stream:
                    stream.close()

    def ps(self, args: list[str], timeout: int = 120) -> subprocess.CompletedProcess:
        return subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", *args],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                              env=powershell_env())

    def start_helper(self, mode: str) -> None:
        ready = self.helper_dir / f"ready-{len(self.helpers)}.flag"
        proc = subprocess.Popen([POWERSHELL, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                                 str(self.helper_dir / "helper.ps1"), "-Name", self.mutex, "-Ready", str(ready),
                                 "-Release", str(self.release), "-Mode", mode],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=powershell_env())
        self.helpers.append(proc)
        deadline = time.monotonic() + 60
        while not ready.exists():
            if proc.poll() is not None:
                self.fail(f"helper exited early: {proc.stdout.read().decode(errors='replace')[:200]}")
            if time.monotonic() > deadline:
                self.fail("helper did not become ready")
            time.sleep(0.1)

    def run_runner(self, *flags: str) -> subprocess.CompletedProcess:
        env = powershell_env()
        env["II_TEST_MARKER"] = str(self.marker)
        return subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                               str(self.root / "scripts" / RUNNER.name), *flags],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120, env=env)

    def invocations(self) -> int:
        return self.marker.read_text(encoding="utf-8").count("invoked") if self.marker.exists() else 0

    def lines(self, done: subprocess.CompletedProcess) -> list[str]:
        return [line.strip() for line in done.stdout.splitlines() if line.strip()]

    def test_1_v342_busy_exits_75_without_side_effects(self) -> None:
        self.start_helper("hold")
        before = snapshot(self.root)
        done = self.run_runner("-V342SecOnly")
        self.assertEqual(done.returncode, 75, done.stdout + done.stderr)
        self.assertEqual(self.lines(done), [FAILED_LINE])
        self.assertEqual(self.invocations(), 0)
        # The wrapper writes nothing before the lock (data\cache already exists; no log is appended before the lock).
        self.assertEqual(snapshot(self.root), before)

    def test_2_v342_free_runs_cycle(self) -> None:
        done = self.run_runner("-V342SecOnly")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.lines(done), [STATUS_LINE])
        self.assertEqual(self.invocations(), 1)

    def test_3_legacy_busy_is_unchanged_skip(self) -> None:
        self.start_helper("hold")
        before = snapshot(self.root)
        done = self.run_runner()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.lines(done), [SKIPPED_LINE])
        self.assertEqual(self.invocations(), 0)
        self.assertEqual(snapshot(self.root), before)

    def test_4_abandoned_mutex_counts_as_acquired(self) -> None:
        self.start_helper("abandon")
        done = self.run_runner("-V342SecOnly")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.lines(done), [STATUS_LINE])
        self.assertEqual(self.invocations(), 1)

    def test_5_busy_run_does_not_spend_the_slot(self) -> None:
        self.start_helper("hold")
        busy = self.run_runner("-V342SecOnly")
        self.assertEqual(busy.returncode, 75, busy.stdout + busy.stderr)
        self.assertEqual(self.invocations(), 0)
        self.release.write_text("x", encoding="utf-8")
        self.helpers[0].wait(timeout=60)
        again = self.run_runner("-V342SecOnly")
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assertEqual(self.lines(again), [STATUS_LINE])
        self.assertEqual(self.invocations(), 1)


if __name__ == "__main__":
    unittest.main()
