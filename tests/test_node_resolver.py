from __future__ import annotations
import os, subprocess, tempfile, unittest
from pathlib import Path
from tests.test_ci_python_bootstrap import native_shells

ROOT = Path(__file__).resolve().parents[1]

@unittest.skipUnless(os.name == "nt", "Windows Node resolver")
class NodeResolverTests(unittest.TestCase):
    def _run_ps(self, executable: str, body: str, *extra: str) -> str:
        with tempfile.TemporaryDirectory(prefix="ii-node-") as tmp:
            sp = Path(tmp) / "run.ps1"; sp.write_text(body, encoding="utf-8")
            args = [executable, "-NoProfile", "-NonInteractive", "-File", str(sp), str(ROOT / "scripts/resolve_node.ps1"), *(a.replace("{TMP}", tmp) for a in extra)]
            res = subprocess.run(args, capture_output=True, text=True, errors="backslashreplace", timeout=45)
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr); return res.stdout

    def test_current_process_overrides_stale_exports_for_local_callers(self):
        body = (r'''param([string]$Resolver)
$ErrorActionPreference='Stop'; $env:PROJECT_NODE='Z:\stale-node.exe'; $env:PROJECT_NPM='Z:\stale-npm.cmd'
Remove-Item Env:GITHUB_ENV -ErrorAction SilentlyContinue; & $Resolver
$selected=@($env:PROJECT_NODE,$env:NODE_FOR_RUNNER) | Where-Object { -not [string]::IsNullOrWhiteSpace($_) } | Select-Object -First 1
if (-not (Test-Path -LiteralPath $selected -PathType Leaf)) { throw 'STALE_NODE_SELECTED' }
if (-not (Test-Path -LiteralPath $env:PROJECT_NPM -PathType Leaf)) { throw 'STALE_NPM_SELECTED' }
& $selected --version | Out-Null; if ($LASTEXITCODE -ne 0) { throw 'NODE_CALLER_FAILED' }
& $env:PROJECT_NPM --version | Out-Null; if ($LASTEXITCODE -ne 0) { throw 'NPM_CALLER_FAILED' }
Write-Output 'CURRENT_PROCESS_EXPORTS_PASS' ''')
        for exe in native_shells(self):
            with self.subTest(shell=exe): self.assertIn("CURRENT_PROCESS_EXPORTS_PASS", self._run_ps(exe, body))

    def test_resolution_and_ci_export_failures_clear_ambient_exports(self):
        body = (r'''param([string]$Resolver,[string]$Root)
$ErrorActionPreference='Stop'
foreach($mode in @('resolution','ci-validation','ci-write')) {
    $env:PROJECT_NODE='Z:\stale-node.exe'; $env:PROJECT_NPM='Z:\stale-npm.cmd'; Remove-Item Env:GITHUB_ENV -ErrorAction SilentlyContinue
    $minimum='999.0.0'
    if($mode -ne 'resolution') { $minimum='20.0.0'; $env:GITHUB_ENV=$Root; $env:RUNNER_TEMP=if($mode -eq 'ci-validation'){''}else{$Root} }
    try { & $Resolver -MinimumVersion $minimum; throw 'UNEXPECTED_SUCCESS' } catch { if($_.Exception.Message -eq 'UNEXPECTED_SUCCESS'){throw} }
    if($env:PROJECT_NODE -or $env:PROJECT_NPM){throw 'STALE_EXPORT_RETAINED'}
}
Write-Output 'FAILURE_EXPORTS_CLEARED' ''')
        for exe in native_shells(self):
            with self.subTest(shell=exe): self.assertIn("FAILURE_EXPORTS_CLEARED", self._run_ps(exe, body, "{TMP}"))
