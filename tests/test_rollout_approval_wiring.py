"""Native argument plumbing only; every collector/publisher dependency is fake."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests.test_scheduled_collector_bootstrap import shells

ROOT = Path(__file__).resolve().parents[1]
REFRESH = ROOT / "scripts/run_production_sealed_refresh.ps1"
BOOTSTRAP = ROOT / "scripts/ScheduledCollectorBootstrap.ps1"


def quote(path: Path) -> str:
    return str(path).replace("'", "''")


class RolloutApprovalWiringTests(unittest.TestCase):
    def test_bootstrap_forwards_explicit_rollout_fields_and_preserves_normal_defaults(self):
        for shell in shells(self):
            for rollout in (False, True):
                with self.subTest(shell=Path(shell).name, rollout=rollout), tempfile.TemporaryDirectory() as temp:
                    root = Path(temp)
                    (root / "scripts").mkdir()
                    (root / "scripts/run_production_sealed_refresh.ps1").write_text(
                        "param([Parameter(Mandatory)][string]$SnapshotRoot,[switch]$RequireApprovedAllowance,"
                        "[string]$ApprovedAllowancePath='')\n"
                        "$r=@{snapshot=$SnapshotRoot;required=[bool]$RequireApprovedAllowance;path=$ApprovedAllowancePath}\n"
                        "$r | ConvertTo-Json -Compress | Set-Content -LiteralPath "
                        f"'{quote(root / 'observed.json')}' -Encoding UTF8\nexit 0\n", encoding="utf-8")
                    approved = root / "allowance with spaces.json"
                    args = [shell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                            str(BOOTSTRAP), "-Python", sys.executable, "-RuntimeRoot", str(root),
                            "-SnapshotRoot", str(root / "snapshots")]
                    if rollout:
                        args += ["-RequireApprovedAllowance", "-ApprovedAllowancePath", str(approved)]
                    result = subprocess.run(args, capture_output=True, encoding="utf-8", errors="replace", timeout=45)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    observed = json.loads((root / "observed.json").read_text(encoding="utf-8-sig"))
                    self.assertEqual(observed, {"snapshot": str(root / "snapshots"), "required": rollout,
                                                "path": str(approved) if rollout else ""})

    def test_independent_product_branch_keeps_rollout_mode_even_without_a_path(self):
        for shell in shells(self):
            with self.subTest(shell=Path(shell).name), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                script = root / "probe.ps1"
                script.write_text(r'''
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
$tokens=$null; $errors=$null
$ast=[Management.Automation.Language.Parser]::ParseFile('__SOURCE__',[ref]$tokens,[ref]$errors)
if ($errors.Count) { throw 'SOURCE_PARSE_FAILED' }
$fn=@($ast.FindAll({param($a) $a -is [Management.Automation.Language.FunctionDefinitionAst] -and $a.Name -eq 'Invoke-IndependentProductsAfterMachineFailure'},$true))
if ($fn.Count -ne 1) { throw 'SOURCE_FUNCTION_NOT_UNIQUE' }
. ([ScriptBlock]::Create($fn[0].Extent.Text))
$PostSealBudgetSeconds=0; $runStarted=Get-Date; $RefreshTimeoutSeconds=1
$repo='__ROOT__'; $runsRoot='__ROOT__'; $logDir='__ROOT__'; $py='Fake-Python'
$script:Captured=@()
function Fake-Python { param([Parameter(ValueFromRemainingArguments=$true)][object[]]$NativeArgs)
    if ([string]$NativeArgs[0] -like '*sync_sealed_snapshot_kv.py') { $script:Captured=@($NativeArgs) }
}
function Invoke-LoggedNative { param([scriptblock]$Action) & $Action | Out-Null; return [pscustomobject]@{Code=0;Lines=@()} }
function Invoke-BoundedScript { throw 'COLLECTOR_MUST_NOT_RUN' }
function Assert-PlainLocalRefreshPath { param($Path) }
function Read-RetainedPublisherOutcome { param($Value) return $null }
function Get-PrintedRunId { param($Value) return '20261101T120000Z-aaaaaaaaaaaa' }
function Read-SafeSyncOutcome { param($Path,$Run)
    return [pscustomobject]@{status='SUCCEEDED';pointer_state='READBACK_CONFIRMED';error_category='NONE'}
}
foreach($mode in @('normal','path','missing')) {
    $script:Captured=@()
    if($mode -eq 'normal') { $r=Invoke-IndependentProductsAfterMachineFailure }
    elseif($mode -eq 'path') { $r=Invoke-IndependentProductsAfterMachineFailure -RequireApprovedAllowance -ApprovedAllowancePath 'approval with spaces.json' }
    else { $r=Invoke-IndependentProductsAfterMachineFailure -RequireApprovedAllowance }
    if($r.status -ne 'PRODUCTS_PUBLISHED') { throw 'FAKE_BRANCH_DID_NOT_COMPLETE' }
    $hasMode=$script:Captured -contains '--require-approved-allowance'
    if($hasMode -ne ($mode -ne 'normal')) { throw 'ROLLOUT_MODE_LOST' }
    $index=[Array]::IndexOf($script:Captured,'--approved-allowance')
    if($mode -eq 'path') {
        if($index -lt 0 -or $script:Captured[$index+1] -cne 'approval with spaces.json') { throw 'ALLOWANCE_PATH_SPLIT_OR_LOST' }
    } elseif($index -ge 0) { throw 'UNREQUESTED_ALLOWANCE_PATH' }
}
Write-Output 'ROLLOUT_BRANCH_ARGUMENTS=PASS'
'''.replace("__SOURCE__", quote(REFRESH)).replace("__ROOT__", quote(root)), encoding="utf-8")
                result = subprocess.run([shell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script)],
                                        capture_output=True, encoding="utf-8", errors="replace", timeout=45)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn("ROLLOUT_BRANCH_ARGUMENTS=PASS", result.stdout)

    def test_both_refresh_paths_forward_explicit_options_without_environment_mode(self):
        text = REFRESH.read_text(encoding="utf-8")
        commands = [line for line in text.splitlines() if "$synced = Invoke-LoggedNative" in line and "sync_sealed_snapshot_kv.py" in line]
        self.assertEqual(len(commands), 2)
        self.assertTrue(all("@admissionArgs" in line for line in commands))
        # Machine preseal does not publish; it must not accept dead budget
        # parameters that could be mistaken for consumed admission authority.
        self.assertIn("Invoke-MachinePresealDaily # local preseal only", text)
        preseal = re.search(r"(?ms)^function Invoke-MachinePresealDaily \{(?P<body>.*?)^\}", text)
        self.assertIsNotNone(preseal)
        self.assertNotIn("RequireApprovedAllowance", preseal.group("body"))
        self.assertNotIn("ApprovedAllowancePath", preseal.group("body"))
        self.assertIn("$script:IndependentProducts=Invoke-IndependentProductsAfterMachineFailure -RequireApprovedAllowance:$RequireApprovedAllowance -ApprovedAllowancePath $ApprovedAllowancePath", text)
        self.assertNotIn("$env:RequireApprovedAllowance", text)


if __name__ == "__main__":
    unittest.main()
