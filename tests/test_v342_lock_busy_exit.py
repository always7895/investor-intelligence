"""v3.4.2 scheduled runner: a busy operation lock is a FAILED run (exit 75), never a silent success."""
from __future__ import annotations

import hashlib, itertools, os, shutil, subprocess, sys, tempfile, time, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]; RUNNER, LOCK = ROOT / "scripts/run_production_sealed_refresh.ps1", ROOT / "scripts/v213_operation_lock.ps1"
PRODUCTION_LITERAL, PRODUCTION_FRAGMENT = b"'Local\\InvestorIntelligence_V213_R75_OPERATION'", b"InvestorIntelligence_V213_R75_OPERATION"
FAILED_LINE = "V342_SCHEDULED_REFRESH_FAILED phase=LOCK code=V342_OPERATION_LOCK_BUSY pointer_state=NOT_ATTEMPTED"
SKIPPED_LINE = "SEALED_REFRESH_SKIPPED phase=LOCK maintenance=NOT_ADMITTED busy=True"
STATUS_LINE = '{"status":"STUB_CYCLE_OK"}'
POWERSHELL = shutil.which("powershell.exe") or shutil.which("powershell")
COUNTER = itertools.count(1)
STUB_CYCLE = f"import os\nopen(os.environ['II_TEST_MARKER'],'a',encoding='utf-8').write('invoked\\n')\nprint('{STATUS_LINE}')\n"
HELPER = r'''param([string]$Name,[string]$Ready,[string]$Release,[string]$Mode)
$ErrorActionPreference='Stop'; $m=New-Object Threading.Mutex($false,$Name)
if($Mode -eq 'abandon'){
 Add-Type -TypeDefinition 'using System.Threading;public static class AbandonHelper{public static void Run(Mutex m){Thread t=new Thread(delegate(){m.WaitOne();});t.Start();t.Join();}}'
 [AbandonHelper]::Run($m)
}else{ if(-not $m.WaitOne(0)){throw 'HELPER_NOT_ACQUIRED'} }
Set-Content -LiteralPath $Ready -Value 'ready'; $dl=(Get-Date).AddSeconds(120)
while(-not (Test-Path -LiteralPath $Release) -and (Get-Date) -lt $dl){Start-Sleep -Milliseconds 100}
if($Mode -ne 'abandon'){try{$m.ReleaseMutex()}catch{}}; $m.Dispose()'''

def powershell_env() -> dict:
    env = dict(os.environ); env["PROJECT_PYTHON"] = sys.executable
    env["PSModulePath"] = os.pathsep.join([os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "WindowsPowerShell", "Modules"),
                                          os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "system32", "WindowsPowerShell", "v1.0", "Modules")])
    return env

def snapshot(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): "<dir>" if p.is_dir() else hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob("*"))}

@unittest.skipUnless(os.name == "nt" and POWERSHELL, "Windows PowerShell 5.1 required")
class LockBusyExitTests(unittest.TestCase):
    def setUp(self) -> None:
        self.base = Path(tempfile.mkdtemp(prefix="ii-lockbusy-")); self.addCleanup(shutil.rmtree, self.base, True)
        self.root, self.helper_dir, self.marker, self.release = self.base / "runtime", self.base / "helper", self.base / "marker.txt", self.base / "helper/release.flag"
        scripts = self.root / "scripts"; scripts.mkdir(parents=True); (self.root / "data/cache").mkdir(parents=True); self.helper_dir.mkdir()
        self.mutex = f"Local\\IIHarnessTest_{os.getpid()}_{next(COUNTER)}_{time.monotonic_ns()}"; self.assertNotIn("InvestorIntelligence", self.mutex)
        shutil.copyfile(RUNNER, scripts / RUNNER.name); original = LOCK.read_bytes(); self.assertEqual(original.count(PRODUCTION_LITERAL), 1)
        copy = original.replace(PRODUCTION_LITERAL, ("'" + self.mutex + "'").encode("ascii")); self.assertNotIn(PRODUCTION_FRAGMENT, copy)
        diff = [(a, b) for a, b in zip(original.splitlines(), copy.splitlines()) if a != b]
        self.assertEqual((len(original.splitlines()), len(diff)), (len(copy.splitlines()), 1))
        self.assertEqual(diff[0][0].replace(PRODUCTION_LITERAL, b"X"), diff[0][1].replace(("'" + self.mutex + "'").encode(), b"X"))
        (scripts / LOCK.name).write_bytes(copy); (scripts / "v342_cycle.py").write_text(STUB_CYCLE, encoding="utf-8")
        (self.helper_dir / "helper.ps1").write_text(HELPER, encoding="utf-8"); self.helpers: list[subprocess.Popen] = []; self.addCleanup(self.stop_helpers)
    def stop_helpers(self) -> None:
        self.release.write_text("x", encoding="utf-8")
        for p in self.helpers:
            try: p.wait(timeout=30)
            except subprocess.TimeoutExpired: p.kill()
            for s in (p.stdout, p.stderr):
                if s: s.close()
    def start_helper(self, mode: str) -> None:
        ready = self.helper_dir / f"ready-{len(self.helpers)}.flag"
        p = subprocess.Popen([POWERSHELL, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(self.helper_dir / "helper.ps1"),
                              "-Name", self.mutex, "-Ready", str(ready), "-Release", str(self.release), "-Mode", mode], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=powershell_env())
        self.helpers.append(p); deadline = time.monotonic() + 60
        while not ready.exists():
            if p.poll() is not None: self.fail(f"helper exited early: {p.stdout.read().decode(errors='replace')[:200]}")
            if time.monotonic() > deadline: self.fail("helper did not become ready")
            time.sleep(0.1)
    def run_runner(self, *flags: str) -> subprocess.CompletedProcess:
        env = {**powershell_env(), "II_TEST_MARKER": str(self.marker)}
        return subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(self.root / "scripts" / RUNNER.name), *flags],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120, env=env)
    def invocations(self) -> int: return self.marker.read_text(encoding="utf-8").count("invoked") if self.marker.exists() else 0
    lines = staticmethod(lambda done: [l.strip() for l in done.stdout.splitlines() if l.strip()])
    def test_1_v342_busy_exits_75_and_3_legacy_busy_skips(self) -> None:
        self.start_helper("hold")
        for flags, exp_rc, exp_line in ((("-V342SecOnly",), 75, FAILED_LINE), ((), 0, SKIPPED_LINE)):
            before = snapshot(self.root); done = self.run_runner(*flags)
            self.assertEqual((done.returncode, self.lines(done), self.invocations(), snapshot(self.root)), (exp_rc, [exp_line], 0, before), done.stdout + done.stderr)
        self.release.write_text("x", encoding="utf-8"); self.helpers[0].wait(timeout=60)
        again = self.run_runner("-V342SecOnly")
        self.assertEqual((again.returncode, self.lines(again), self.invocations()), (0, [STATUS_LINE], 1))
    def test_2_free_and_4_abandoned_mutex_run_cycle(self) -> None:
        for abandon in (False, True):
            if abandon: self.start_helper("abandon")
            done = self.run_runner("-V342SecOnly")
            self.assertEqual((done.returncode, self.lines(done)), (0, [STATUS_LINE]), done.stdout + done.stderr)
        self.assertEqual(self.invocations(), 2)

if __name__ == "__main__": unittest.main()
